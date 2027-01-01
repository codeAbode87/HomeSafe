package com.meticulouscreations.homesafe.github

import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import androidx.compose.ui.graphics.toArgb
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.meticulouscreations.homesafe.PlatformContext
import com.meticulouscreations.homesafe.data.ApiKeyStoreName
import com.meticulouscreations.homesafe.data.NotificationMuteStore
import com.meticulouscreations.homesafe.data.createApiKeyStore
import com.meticulouscreations.homesafe.data.createSilentChannel
import com.meticulouscreations.homesafe.ui.notification.NotificationGlyph
import com.meticulouscreations.homesafe.ui.notification.drawableRes
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.github_channel
import homesafe.shared.generated.resources.github_contributor_notice
import homesafe.shared.generated.resources.github_draft_notice
import homesafe.shared.generated.resources.github_expired
import homesafe.shared.generated.resources.github_interval
import homesafe.shared.generated.resources.github_notice
import io.ktor.client.HttpClient
import io.ktor.client.engine.okhttp.OkHttp
import io.ktor.client.plugins.HttpTimeout
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.Json
import org.jetbrains.compose.resources.getString
import java.util.concurrent.TimeUnit

private const val REQUEST_TIMEOUT_MS = 30_000L
private const val DRAFT_TIMEOUT_MS = 150_000L

// A worker gets ten minutes; three drafts at their slowest fit.
private const val MAX_DRAFTED = 3
internal const val CHANNEL = "github_apksim"
internal const val NUMBER = "number"
internal const val KIND = "kind"
internal const val CONTRIBUTORS_EXTRA = "contributors"

internal fun gitHubClient() = HttpClient(OkHttp) {
    followRedirects = false
    install(HttpTimeout) { requestTimeoutMillis = REQUEST_TIMEOUT_MS }
    engine {
        // Never replay a public comment after a connection failure.
        config { retryOnConnectionFailure(false) }
    }
}

internal class GitHubStore(private val context: Context) {
    private val prefs = createApiKeyStore(PlatformContext(context), ApiKeyStoreName(CHANNEL, "github_token"))
    private val work get() = WorkManager.getInstance(context)
    val enabled get() = prefs.string("enabled") == "true"
    val connected get() = prefs.string("connected") == "true"
    val viewer get() = prefs.string("viewer")
    fun token() = prefs.apiKey()

    val replies = GitHubDraftStore(context, this)

    fun connect(token: String, inbox: Inbox) {
        prefs.saveApiKey(token)
        check(prefs.apiKey() == token)
        prefs.saveString("connected", "true")
        prefs.saveString("viewer", inbox.viewer.login)
        setAlerts(true, inbox)
    }

    fun saveViewer(login: String) = prefs.saveString("viewer", login)

    fun setAlerts(on: Boolean, inbox: Inbox) {
        if (on) {
            saveCursor(Cursor.after(inbox))
            prefs.saveString("enabled", "true")
            val request = PeriodicWorkRequestBuilder<GitHubWorker>(15, TimeUnit.MINUTES)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            work.enqueueUniquePeriodicWork(CHANNEL, ExistingPeriodicWorkPolicy.CANCEL_AND_REENQUEUE, request)
        } else {
            stop()
        }
    }

    fun disconnect() {
        stop()
        prefs.saveApiKey(null)
        prefs.saveString("connected", null)
        prefs.saveString("viewer", null)
        prefs.saveString("cursor", null)
        replies.clear()
    }

    private fun stop() {
        prefs.saveString("enabled", null)
        work.cancelUniqueWork(CHANNEL)
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.activeNotifications.filter { it.notification.channelId == CHANNEL }.forEach { manager.cancel(it.tag, it.id) }
    }

    fun cursor() = prefs.string("cursor")?.let { Json.decodeFromString<Cursor>(it) }

    fun saveCursor(cursor: Cursor) = prefs.saveString("cursor", Json.encodeToString(cursor))
}

class GitHubWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    private val store = GitHubStore(applicationContext)
    private val manager = applicationContext.getSystemService(NotificationManager::class.java)

    override suspend fun doWork(): Result {
        if (!store.enabled) return Result.success()
        val token = store.token()
        return try {
            if (token == null) throw GitHubDenied()
            val inbox = gitHubClient().use { GitHub(it, token).inbox() }
            if (isStopped || !store.enabled || store.token() != token) return Result.success()
            val previous = store.cursor()
            val alerts = inbox.alertsSince(previous)
            for ((question, post) in alerts) {
                show(title(question, post), question.title, question)
            }
            store.saveCursor(Cursor.after(inbox, previous))
            // The alerts are out and won't be repeated, so a draft that fails costs only itself.
            alerts.filter { (question, post) -> question.draftTarget(inbox.viewer.login)?.id == post.id }
                .take(MAX_DRAFTED)
                .forEach { (question, post) -> addDraft(question, post, inbox) }
            Result.success()
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: GitHubDenied) {
            if (store.enabled && store.token() == token) show(getString(Res.string.github_channel), getString(Res.string.github_expired))
            Result.success()
        } catch (_: Exception) {
            Result.retry()
        }
    }

    private suspend fun title(question: Question, post: Post) = getString(
        if (question.contributors) Res.string.github_contributor_notice else Res.string.github_notice,
        question.number,
        checkNotNull(post.author).login,
    )

    /** Puts Claude's draft in the alert already showing for [question], unless it has been opened or swiped away since. */
    private suspend fun addDraft(question: Question, post: Post, inbox: Inbox) {
        if (!store.replies.on || !canNotify()) return
        val draft = try {
            withTimeoutOrNull(DRAFT_TIMEOUT_MS) { store.replies.draft(question, inbox) }
        } catch (_: CancellationException) {
            // The check itself being stopped, or only the draft: drafts were switched off.
            currentCoroutineContext().ensureActive()
            null
        } catch (_: Exception) {
            null
        } ?: return
        if (manager.activeNotifications.none { it.tag == CHANNEL && it.id == question.noticeId }) return
        show(title(question, post), getString(Res.string.github_draft_notice, question.title, draft.text), question, update = true)
    }

    private fun canNotify() = !NotificationMuteStore.isMuted(applicationContext) && manager.areNotificationsEnabled()

    private suspend fun show(title: String, body: String, question: Question? = null, update: Boolean = false) {
        if (isStopped || !store.enabled) return
        if (!canNotify()) return
        manager.createSilentChannel(CHANNEL, getString(Res.string.github_channel), getString(Res.string.github_interval), NotificationManager.IMPORTANCE_HIGH)
        val intent = Intent(applicationContext, GitHubActivity::class.java).apply {
            if (question != null) {
                putExtra(NUMBER, question.number)
                putExtra(KIND, question.kind)
                putExtra(CONTRIBUTORS_EXTRA, question.contributors)
            }
        }
        val id = question?.noticeId ?: 0
        val tap = PendingIntent.getActivity(applicationContext, id, intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val notice = Notification.Builder(applicationContext, CHANNEL)
            .setSmallIcon(NotificationGlyph.GITHUB.drawableRes)
            .setColor(GitHubAccent.toArgb())
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(Notification.BigTextStyle().bigText(body))
            .setContentIntent(tap)
            .setOnlyAlertOnce(question == null || update)
            .setAutoCancel(true)
            .build()
        manager.notify(CHANNEL, id, notice)
    }
}
