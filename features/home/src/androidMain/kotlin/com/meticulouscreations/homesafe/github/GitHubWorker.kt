package com.meticulouscreations.homesafe.github

import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.meticulouscreations.homesafe.PlatformContext
import com.meticulouscreations.homesafe.assistant.AnthropicApi
import com.meticulouscreations.homesafe.assistant.assistantHttpClient
import com.meticulouscreations.homesafe.assistant.savedModel
import com.meticulouscreations.homesafe.data.ApiKeyStoreName
import com.meticulouscreations.homesafe.data.NotificationMuteStore
import com.meticulouscreations.homesafe.data.SignedInKeys
import com.meticulouscreations.homesafe.data.createApiKeyStore
import com.meticulouscreations.homesafe.data.createSilentChannel
import com.meticulouscreations.homesafe.shared.R
import com.meticulouscreations.homesafe.vault.HouseholdKeys
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.github_channel
import homesafe.shared.generated.resources.github_draft_notice
import homesafe.shared.generated.resources.github_expired
import homesafe.shared.generated.resources.github_interval
import homesafe.shared.generated.resources.github_notice
import io.ktor.client.HttpClient
import io.ktor.client.engine.okhttp.OkHttp
import io.ktor.client.plugins.HttpTimeout
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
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
    private val claude = createApiKeyStore(PlatformContext(context), ApiKeyStoreName("github_drafts", "claude_key"))
    private val work get() = WorkManager.getInstance(context)
    val enabled get() = prefs.string("enabled") == "true"
    val connected get() = prefs.string("connected") == "true"
    val viewer get() = prefs.string("viewer")
    fun token() = prefs.apiKey()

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
        prefs.saveString("drafts", null)
        saveDraftKey(null)
    }

    private fun stop() {
        prefs.saveString("enabled", null)
        work.cancelUniqueWork(CHANNEL)
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.activeNotifications.filter { it.notification.channelId == CHANNEL }.forEach { manager.cancel(it.tag, it.id) }
    }

    fun cursor() = prefs.string("cursor")?.let { Json.decodeFromString<Cursor>(it) }

    fun saveCursor(cursor: Cursor) = prefs.saveString("cursor", Json.encodeToString(cursor))

    var draftsOn: Boolean
        get() = claude.string("off") != "true"
        set(on) = claude.saveString("off", if (on) null else "true")

    val hasDraftKey get() = claude.apiKey() != null

    fun saveDraftKey(key: String?) = claude.saveApiKey(key)

    /** This phone's own key for drafts, or the household's while the app is signed in, which is never copied here. */
    fun claudeKey(): String? = claude.apiKey() ?: SignedInKeys.current(HouseholdKeys.ANTHROPIC)

    fun drafts(): Map<String, ReplyDraft> = prefs.string("drafts")?.let { runCatching { Json.decodeFromString<Map<String, ReplyDraft>>(it) }.getOrNull() }.orEmpty()

    /**
     * Drafts a reply to [question] and keeps it, unless one is kept already and it isn't wanted
     * [again]. One at a time for the whole app: the inbox, an open thread and the background check
     * can all want the same one, and each is paid for.
     */
    suspend fun draft(question: Question, inbox: Inbox?, again: Boolean = false): ReplyDraft? = oneAtATime.withLock {
        if (!again) drafts().draftFor(question, viewer)?.let { return it }
        val key = claudeKey() ?: return null
        val token = token() ?: return null
        val model = createApiKeyStore(PlatformContext(context), ApiKeyStoreName.ASSISTANT).savedModel()
        val draft = gitHubClient().use { client ->
            assistantHttpClient().use { claudeClient ->
                val github = GitHub(client, token)
                GitHubDrafter(github, AnthropicApi(claudeClient)).draft(key, model, question, inbox ?: github.inbox())
            }
        }
        // Disconnected, or connected as someone else, while Claude was writing.
        if (draft == null || token() != token) return null
        prefs.saveString("drafts", Json.encodeToString(drafts().with(question.id, draft)))
        draft
    }

    private companion object {
        val oneAtATime = Mutex()
    }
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
            alerts.take(MAX_DRAFTED).forEach { (question, post) -> addDraft(question, post, inbox) }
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

    private suspend fun title(question: Question, post: Post) = getString(Res.string.github_notice, question.number, checkNotNull(post.author).login)

    /** Puts Claude's draft in the alert already showing for [question], unless it has been opened or swiped away since. */
    private suspend fun addDraft(question: Question, post: Post, inbox: Inbox) {
        if (!store.draftsOn) return
        val draft = try {
            withTimeoutOrNull(DRAFT_TIMEOUT_MS) { store.draft(question, inbox) }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            null
        } ?: return
        if (manager.activeNotifications.none { it.tag == CHANNEL && it.id == noticeId(question) }) return
        show(title(question, post), getString(Res.string.github_draft_notice, question.title, draft.text), question, update = true)
    }

    // Discussions are numbered apart from issues and pull requests, so #5 can exist as both.
    private fun noticeId(question: Question) = question.number * 2 + if (question.kind == "Discussion") 1 else 0

    private suspend fun show(title: String, body: String, question: Question? = null, update: Boolean = false) {
        if (isStopped || !store.enabled) return
        if (NotificationMuteStore.isMuted(applicationContext) || !manager.areNotificationsEnabled()) return
        manager.createSilentChannel(CHANNEL, getString(Res.string.github_channel), getString(Res.string.github_interval), NotificationManager.IMPORTANCE_HIGH)
        val intent = Intent(applicationContext, GitHubActivity::class.java).apply {
            if (question != null) {
                putExtra(NUMBER, question.number)
                putExtra(KIND, question.kind)
            }
        }
        val id = question?.let(::noticeId) ?: 0
        val tap = PendingIntent.getActivity(applicationContext, id, intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val notice = Notification.Builder(applicationContext, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification_summary)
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
