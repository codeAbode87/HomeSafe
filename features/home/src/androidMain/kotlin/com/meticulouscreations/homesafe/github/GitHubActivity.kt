package com.meticulouscreations.homesafe.github

import android.Manifest
import android.app.NotificationManager
import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import android.provider.Settings
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.lifecycleScope
import com.meticulouscreations.homesafe.data.NotificationMuteStore
import com.meticulouscreations.homesafe.text.LocalizedException
import com.meticulouscreations.homesafe.text.UiText
import com.meticulouscreations.homesafe.ui.theme.FrigateTheme
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.github_denied
import homesafe.shared.generated.resources.github_draft_failed
import homesafe.shared.generated.resources.github_failed
import homesafe.shared.generated.resources.github_unconfirmed
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Composable
internal actual fun githubLauncher(): (() -> Unit)? {
    val context = LocalContext.current
    return { context.startActivity(Intent(context, GitHubActivity::class.java)) }
}

private const val MAX_AHEAD = 5

/** A notification can go straight to a thread even with the camera server signed out. */
class GitHubActivity : ComponentActivity() {
    private val store by lazy { GitHubStore(applicationContext) }
    private val manager by lazy { getSystemService(NotificationManager::class.java) }
    private var state by mutableStateOf(GitHubState())
    private var draftJob: Job? = null
    private val permission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { updatePermission() }

    private val actions = object : GitHubActions {
        override fun close() = finish()

        override fun refresh() = load {
            val token = store.token() ?: throw GitHubDenied()
            gitHubClient().use { client ->
                val github = GitHub(client, token)
                val number = intent.getIntExtra(NUMBER, 0)
                if (number > 0) {
                    val question = github.thread(
                        number,
                        checkNotNull(intent.getStringExtra(KIND)),
                        intent.getBooleanExtra(CONTRIBUTORS_EXTRA, false),
                    )
                    state = state.copy(thread = question, viewerLogin = store.viewer ?: state.viewerLogin)
                    startDrafting(listOf(question))
                } else {
                    val inbox = github.inbox()
                    withContext(Dispatchers.IO) { store.saveViewer(inbox.viewer.login) }
                    state = state.copy(inbox = inbox, viewerLogin = inbox.viewer.login, alerts = store.enabled)
                    draftWaiting()
                }
            }
        }

        override fun connect(token: String) = load {
            val inbox = gitHubClient().use { GitHub(it, token).inbox() }
            withContext(Dispatchers.IO) { store.connect(token, inbox) }
            state = state.copy(connected = true, inbox = inbox, viewerLogin = inbox.viewer.login, alerts = true)
            draftWaiting()
            if (!manager.areNotificationsEnabled()) permission.launch(Manifest.permission.POST_NOTIFICATIONS)
        }

        override fun disconnect() {
            draftJob?.cancel()
            store.disconnect()
            intent.removeExtra(NUMBER)
            state = GitHubState()
            updatePermission()
        }

        override fun enable(on: Boolean) {
            store.setAlerts(on, state.inbox ?: return)
            state = state.copy(alerts = on)
            if (on && !state.allowed) allow()
        }

        override fun allow() {
            startActivity(
                Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).apply {
                    putExtra(Settings.EXTRA_APP_PACKAGE, packageName)
                },
            )
        }

        override fun open(question: Question) {
            startActivity(
                Intent(this@GitHubActivity, GitHubActivity::class.java)
                    .putExtra(NUMBER, question.number)
                    .putExtra(KIND, question.kind)
                    .putExtra(CONTRIBUTORS_EXTRA, question.contributors),
            )
        }

        override fun reply(body: String, reviewId: String?) = load(posting = true) {
            val question = checkNotNull(state.thread)
            val token = store.token() ?: throw GitHubDenied()
            val comment = gitHubClient().use { GitHub(it, token).reply(question, body, reviewId) }
            state = state.copy(thread = question.withReply(comment), sentId = comment.id)
        }

        override fun redraft() = startDrafting(listOfNotNull(state.thread), manual = true)

        override fun enableDrafts(on: Boolean) {
            store.replies.on = on
            if (!on) draftJob?.cancel()
            showDrafts()
            if (on) draftWaiting()
        }

        override fun saveDraftKey(key: String?) {
            store.replies.saveKey(key)
            state = state.copy(draftError = null)
            showDrafts()
            draftWaiting()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge(SystemBarStyle.dark(Color.TRANSPARENT), SystemBarStyle.dark(Color.TRANSPARENT))
        super.onCreate(savedInstanceState)
        // The setup view may hold a credential. Keep it out of recent-app snapshots.
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        state = GitHubState(connected = store.connected, viewerLogin = store.viewer, alerts = store.enabled)
        setContent { FrigateTheme { GitHubScreen(state, actions) } }
        if (state.connected) actions.refresh()
    }

    override fun onResume() {
        super.onResume()
        updatePermission()
        showDrafts()
        if (!store.connected && state.connected) finish()
    }

    private fun updatePermission() {
        state = state.copy(
            muted = NotificationMuteStore.isMuted(applicationContext),
            allowed = manager.areNotificationsEnabled() && manager.getNotificationChannel(CHANNEL)?.importance != NotificationManager.IMPORTANCE_NONE,
        )
    }

    private fun showDrafts() {
        state = state.copy(drafts = store.replies.all(), draftsOn = store.replies.on, canDraft = store.replies.key() != null, hasDraftKey = store.replies.hasKey)
    }

    /** Only tagged questions count towards the inbox limit. */
    private fun draftWaiting() {
        val inbox = state.inbox ?: return
        startDrafting(inbox.questions, inbox)
    }

    private fun startDrafting(questions: List<Question>, inbox: Inbox? = null, manual: Boolean = false) {
        showDrafts()
        if (!state.draftsOn || !state.canDraft) return
        val viewer = state.resolvedViewerLogin
        val wanted = questions.asSequence()
            .filter { it.draftTarget(viewer, manual) != null }
            .take(MAX_AHEAD)
            .filter { manual || store.replies.isDrafting(it) || state.drafts.draftFor(it, viewer) == null }
            .toList()
        if (wanted.isEmpty()) return
        val before = draftJob
        draftJob = lifecycleScope.launch {
            before?.cancelAndJoin()
            state = state.copy(drafting = true, draftError = null)
            try {
                for (question in wanted) {
                    // One Claude has no reply for doesn't hold up the rest; a bad key or no connection would fail them all.
                    try {
                        store.replies.draft(question, inbox, manual)
                    } catch (none: NoDraftException) {
                        state = state.copy(draftError = none.text)
                    }
                    showDrafts()
                }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (failure: LocalizedException) {
                state = state.copy(draftError = failure.text)
            } catch (_: Exception) {
                state = state.copy(draftError = UiText.of(Res.string.github_draft_failed))
            } finally {
                state = state.copy(drafting = false)
            }
        }
    }

    private fun load(posting: Boolean = false, block: suspend () -> Unit) {
        if (state.busy) return
        state = state.copy(busy = true, error = null)
        lifecycleScope.launch {
            try {
                block()
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: GitHubDenied) {
                state = state.copy(error = Res.string.github_denied)
            } catch (_: Exception) {
                state = state.copy(error = if (posting) Res.string.github_unconfirmed else Res.string.github_failed)
            } finally {
                state = state.copy(busy = false)
            }
        }
    }
}
