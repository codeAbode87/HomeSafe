package com.meticulouscreations.homesafe.github

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Email
import androidx.compose.material3.Button
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import com.meticulouscreations.homesafe.ui.preview.FrigatePreview
import com.meticulouscreations.homesafe.ui.screens.SettingsCaption
import com.meticulouscreations.homesafe.ui.screens.SettingsCard
import com.meticulouscreations.homesafe.ui.screens.SettingsGroup
import com.meticulouscreations.homesafe.ui.screens.SettingsNavRow
import com.meticulouscreations.homesafe.ui.screens.SettingsPage
import com.meticulouscreations.homesafe.ui.screens.SettingsRowDivider
import com.meticulouscreations.homesafe.ui.screens.SettingsToggleRow
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.common_cancel
import homesafe.shared.generated.resources.github_account
import homesafe.shared.generated.resources.github_allow
import homesafe.shared.generated.resources.github_author
import homesafe.shared.generated.resources.github_connect
import homesafe.shared.generated.resources.github_deleted
import homesafe.shared.generated.resources.github_disconnect
import homesafe.shared.generated.resources.github_discussion
import homesafe.shared.generated.resources.github_empty
import homesafe.shared.generated.resources.github_generate
import homesafe.shared.generated.resources.github_inline
import homesafe.shared.generated.resources.github_instructions
import homesafe.shared.generated.resources.github_interval
import homesafe.shared.generated.resources.github_issue
import homesafe.shared.generated.resources.github_muted
import homesafe.shared.generated.resources.github_notifications
import homesafe.shared.generated.resources.github_pending
import homesafe.shared.generated.resources.github_post
import homesafe.shared.generated.resources.github_pr
import homesafe.shared.generated.resources.github_private
import homesafe.shared.generated.resources.github_recent
import homesafe.shared.generated.resources.github_reply
import homesafe.shared.generated.resources.github_repo
import homesafe.shared.generated.resources.github_sent
import homesafe.shared.generated.resources.github_setup
import homesafe.shared.generated.resources.github_summary
import homesafe.shared.generated.resources.github_title
import homesafe.shared.generated.resources.github_token
import homesafe.shared.generated.resources.github_view
import org.jetbrains.compose.resources.StringResource
import org.jetbrains.compose.resources.stringResource

/** Provided by hosts with a background scheduler and a device-local secret store. */
@Composable
internal expect fun githubLauncher(): (() -> Unit)?

@Composable
internal fun GitHubEntry(modifier: Modifier = Modifier) {
    githubLauncher()?.let { open ->
        SettingsGroup(modifier) {
            SettingsNavRow(Icons.Filled.Email, stringResource(Res.string.github_title), stringResource(Res.string.github_summary), open)
        }
    }
}

internal data class GitHubState(
    val connected: Boolean = false,
    val inbox: Inbox? = null,
    val thread: Question? = null,
    val busy: Boolean = false,
    val alerts: Boolean = true,
    val muted: Boolean = false,
    val allowed: Boolean = true,
    val error: StringResource? = null,
    val sentId: String? = null,
)

internal interface GitHubActions {
    fun close()
    fun refresh()
    fun connect(token: String)
    fun disconnect()
    fun enable(on: Boolean)
    fun allow()
    fun open(question: Question)
    fun reply(body: String, reviewId: String?)
}

@Composable
internal fun GitHubScreen(state: GitHubState, actions: GitHubActions, modifier: Modifier = Modifier) {
    SettingsPage(
        title = state.thread?.let { questionLabel(it) } ?: stringResource(Res.string.github_title),
        subtitle = stringResource(Res.string.github_repo),
        onBack = actions::close,
        onRefresh = if (state.connected && !state.busy) actions::refresh else null,
        modifier = modifier.imePadding().navigationBarsPadding(),
    ) {
        if (state.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (state.thread != null) {
            Conversation(state.thread, state, actions)
        } else {
            state.error?.let { SettingsCaption(stringResource(it), error = true) }
            if (!state.connected) {
                ConnectGitHub(state.busy, actions::connect)
            } else {
                state.inbox?.let { inbox ->
                    SettingsCard {
                        Text(stringResource(Res.string.github_account, inbox.viewer.login), style = MaterialTheme.typography.titleMedium)
                        SettingsToggleRow(
                            title = stringResource(Res.string.github_notifications),
                            description = stringResource(Res.string.github_interval),
                            checked = state.alerts,
                            onCheckedChange = actions::enable,
                            enabled = !state.busy,
                        )
                        if (state.alerts && state.muted) SettingsCaption(stringResource(Res.string.github_muted))
                        if (state.alerts && !state.allowed) {
                            OutlinedButton(onClick = actions::allow) { Text(stringResource(Res.string.github_allow)) }
                        }
                    }
                    if (!state.busy) {
                        TextButton(onClick = actions::disconnect) { Text(stringResource(Res.string.github_disconnect)) }
                    }
                    Text(stringResource(Res.string.github_recent), style = MaterialTheme.typography.titleMedium)
                    val questions = inbox.questions
                    if (questions.isEmpty()) SettingsCaption(stringResource(Res.string.github_empty))
                    SettingsGroup {
                        questions.forEachIndexed { index, question ->
                            if (index > 0) SettingsRowDivider()
                            SettingsNavRow(Icons.Filled.Email, question.title, questionLabel(question), { actions.open(question) })
                        }
                    }
                }
                if (!state.busy && state.inbox == null) {
                    TextButton(onClick = actions::disconnect) { Text(stringResource(Res.string.github_disconnect)) }
                }
            }
        }
    }
}

@Composable
private fun questionLabel(question: Question): String {
    val label = when (question.kind) {
        "Discussion" -> Res.string.github_discussion
        "PullRequest" -> Res.string.github_pr
        else -> Res.string.github_issue
    }
    return stringResource(label, question.number)
}

@Composable
private fun ConnectGitHub(busy: Boolean, onConnect: (String) -> Unit) {
    // Never save a token in the Activity state bundle.
    var token by remember { mutableStateOf("") }
    val uri = LocalUriHandler.current
    SettingsCard {
        Text(stringResource(Res.string.github_setup), style = MaterialTheme.typography.titleLarge)
        Text(stringResource(Res.string.github_instructions), style = MaterialTheme.typography.bodyMedium)
        OutlinedButton(onClick = { uri.openUri(TOKEN_URL) }) { Text(stringResource(Res.string.github_generate)) }
        OutlinedTextField(
            value = token,
            onValueChange = { token = it.trim() },
            modifier = Modifier.fillMaxWidth(),
            label = { Text(stringResource(Res.string.github_token)) },
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
            visualTransformation = PasswordVisualTransformation(),
            singleLine = true,
            enabled = !busy,
        )
        SettingsCaption(stringResource(Res.string.github_private))
        Button(onClick = { onConnect(token) }, enabled = token.isNotBlank() && !busy, modifier = Modifier.fillMaxWidth()) {
            Text(stringResource(Res.string.github_connect))
        }
    }
}

@Composable
private fun Conversation(question: Question, state: GitHubState, actions: GitHubActions) {
    val uri = LocalUriHandler.current
    var draft by rememberSaveable(question.id, state.sentId) { mutableStateOf("") }
    var target by rememberSaveable(question.id, state.sentId) { mutableStateOf<String?>(null) }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(question.title, style = MaterialTheme.typography.headlineSmall)
        OutlinedButton(onClick = { uri.openUri(question.url) }) { Text(stringResource(Res.string.github_view)) }
    }
    question.posts.forEach { post ->
        SettingsCard {
            val author = post.author?.login ?: stringResource(Res.string.github_deleted)
            Text(stringResource(Res.string.github_author, author, post.createdAt.substringBefore('T')), color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.labelLarge)
            val review = question.reviewThreads.nodes.find { it.id == post.reviewId }
            if (review != null) SettingsCaption(review.line?.let { "${review.path}:$it" } ?: review.path)
            if (post.bodyText.isNotBlank()) Text(post.bodyText, style = MaterialTheme.typography.bodyMedium)
            if (post.id == state.sentId) {
                SettingsCaption(stringResource(if (post.state == "PENDING") Res.string.github_pending else Res.string.github_sent))
            }
            if (review != null && review.comments.nodes.lastOrNull()?.id == post.id) {
                if (target == review.id) {
                    ReplyEditor(draft, { draft = it }, state) { actions.reply(draft, review.id) }
                    TextButton(onClick = { target = null }, enabled = !state.busy) { Text(stringResource(Res.string.common_cancel)) }
                } else {
                    OutlinedButton(onClick = { target = review.id }, enabled = !state.busy) { Text(stringResource(Res.string.github_inline)) }
                }
            }
        }
    }
    if (target == null || question.reviewThreads.nodes.none { it.id == target }) {
        SettingsCard { ReplyEditor(draft, { draft = it }, state) { actions.reply(draft, null) } }
    }
}

@Composable
private fun ReplyEditor(draft: String, onChange: (String) -> Unit, state: GitHubState, onSend: () -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        OutlinedTextField(
            value = draft,
            onValueChange = onChange,
            label = { Text(stringResource(Res.string.github_reply)) },
            modifier = Modifier.fillMaxWidth(),
            enabled = !state.busy,
            minLines = 3,
        )
        state.error?.let { SettingsCaption(stringResource(it), error = true) }
        Button(onClick = onSend, enabled = !state.busy && draft.isNotBlank(), modifier = Modifier.fillMaxWidth()) {
            Text(stringResource(Res.string.github_post))
        }
    }
}

private object PreviewActions : GitHubActions {
    override fun close() = Unit
    override fun refresh() = Unit
    override fun connect(token: String) = Unit
    override fun disconnect() = Unit
    override fun enable(on: Boolean) = Unit
    override fun allow() = Unit
    override fun open(question: Question) = Unit
    override fun reply(body: String, reviewId: String?) = Unit
}

private val sampleQuestion = Question(
    "q1",
    42,
    "Can I run an APK without opening a window?",
    "2026-12-19T08:00:00Z",
    Author("dev"),
    "I want to run a test in CI and save a screenshot. Which flag should I use?",
    Nodes(),
    "Issue",
)

@Preview(name = "GitHub connection", widthDp = 412, heightDp = 915)
@Composable
private fun GitHubConnectPreview() {
    FrigatePreview { GitHubScreen(GitHubState(), PreviewActions) }
}

@Preview(name = "GitHub inbox", widthDp = 412, heightDp = 915)
@Composable
private fun GitHubInboxPreview() {
    val inbox = Inbox(Author("maintainer"), Repository(Nodes(listOf(sampleQuestion)), Nodes()))
    FrigatePreview { GitHubScreen(GitHubState(connected = true, inbox = inbox), PreviewActions) }
}

@Preview(name = "GitHub thread", widthDp = 412, heightDp = 915)
@Composable
private fun GitHubThreadPreview() {
    FrigatePreview { GitHubScreen(GitHubState(connected = true, thread = sampleQuestion), PreviewActions) }
}

@Preview(name = "GitHub review", widthDp = 412, heightDp = 915)
@Composable
private fun GitHubReviewPreview() {
    val post = Post("comment", "2026-12-20T10:00:00Z", Author("reviewer"), "Does this handle a missing window?")
    val review = ReviewThread("thread", "runtime/Window.java", 12, Nodes(listOf(post)))
    val pr = sampleQuestion.copy(kind = "PullRequest", title = "Handle headless mode", bodyText = "Skip window setup.", reviewThreads = Nodes(listOf(review)))
    FrigatePreview { GitHubScreen(GitHubState(connected = true, thread = pr), PreviewActions) }
}
