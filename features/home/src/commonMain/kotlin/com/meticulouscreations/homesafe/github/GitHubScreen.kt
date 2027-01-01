package com.meticulouscreations.homesafe.github

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.OpenInNew
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.ContentPaste
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.NotificationsActive
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Visibility
import androidx.compose.material.icons.filled.VisibilityOff
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.meticulouscreations.homesafe.text.UiText
import com.meticulouscreations.homesafe.text.resolve
import com.meticulouscreations.homesafe.ui.components.PulsingDot
import com.meticulouscreations.homesafe.ui.preview.FrigatePreview
import com.meticulouscreations.homesafe.ui.screens.SettingsGroup
import com.meticulouscreations.homesafe.ui.screens.SettingsNavRow
import com.meticulouscreations.homesafe.ui.theme.LocalFrigateExtraColors
import com.meticulouscreations.homesafe.ui.theme.segmentedCardShape
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.common_back
import homesafe.shared.generated.resources.github_active_count
import homesafe.shared.generated.resources.github_alerts_on
import homesafe.shared.generated.resources.github_alerts_paused
import homesafe.shared.generated.resources.github_alerts_sheet_sub
import homesafe.shared.generated.resources.github_alerts_sheet_title
import homesafe.shared.generated.resources.github_allow
import homesafe.shared.generated.resources.github_badge_code_review
import homesafe.shared.generated.resources.github_badge_draft
import homesafe.shared.generated.resources.github_badge_replied
import homesafe.shared.generated.resources.github_connect
import homesafe.shared.generated.resources.github_contributor_access
import homesafe.shared.generated.resources.github_contributor_label
import homesafe.shared.generated.resources.github_deleted
import homesafe.shared.generated.resources.github_disconnect
import homesafe.shared.generated.resources.github_discussion
import homesafe.shared.generated.resources.github_draft_key
import homesafe.shared.generated.resources.github_draft_key_borrowed
import homesafe.shared.generated.resources.github_draft_key_missing
import homesafe.shared.generated.resources.github_draft_key_remove
import homesafe.shared.generated.resources.github_draft_key_save
import homesafe.shared.generated.resources.github_draft_key_saved
import homesafe.shared.generated.resources.github_drafts
import homesafe.shared.generated.resources.github_drafts_summary
import homesafe.shared.generated.resources.github_empty
import homesafe.shared.generated.resources.github_empty_filter
import homesafe.shared.generated.resources.github_filter_all
import homesafe.shared.generated.resources.github_filter_discussions
import homesafe.shared.generated.resources.github_filter_issues
import homesafe.shared.generated.resources.github_filter_needs_reply
import homesafe.shared.generated.resources.github_filter_prs
import homesafe.shared.generated.resources.github_generate
import homesafe.shared.generated.resources.github_handle
import homesafe.shared.generated.resources.github_hide_token
import homesafe.shared.generated.resources.github_instructions
import homesafe.shared.generated.resources.github_interval
import homesafe.shared.generated.resources.github_issue
import homesafe.shared.generated.resources.github_keystore_badge
import homesafe.shared.generated.resources.github_kind_discussion
import homesafe.shared.generated.resources.github_kind_issue
import homesafe.shared.generated.resources.github_kind_pr
import homesafe.shared.generated.resources.github_muted
import homesafe.shared.generated.resources.github_notifications
import homesafe.shared.generated.resources.github_number
import homesafe.shared.generated.resources.github_paste
import homesafe.shared.generated.resources.github_perm_discussions
import homesafe.shared.generated.resources.github_perm_issues
import homesafe.shared.generated.resources.github_perm_prs
import homesafe.shared.generated.resources.github_perm_repo
import homesafe.shared.generated.resources.github_pr
import homesafe.shared.generated.resources.github_private
import homesafe.shared.generated.resources.github_recent_count
import homesafe.shared.generated.resources.github_repo
import homesafe.shared.generated.resources.github_repo_short
import homesafe.shared.generated.resources.github_section_caught_up
import homesafe.shared.generated.resources.github_section_waiting
import homesafe.shared.generated.resources.github_settings_desc
import homesafe.shared.generated.resources.github_setup
import homesafe.shared.generated.resources.github_setup_subtitle
import homesafe.shared.generated.resources.github_show_token
import homesafe.shared.generated.resources.github_snippet_review
import homesafe.shared.generated.resources.github_snippet_you
import homesafe.shared.generated.resources.github_step_one
import homesafe.shared.generated.resources.github_step_two
import homesafe.shared.generated.resources.github_summary
import homesafe.shared.generated.resources.github_title
import homesafe.shared.generated.resources.github_token
import homesafe.shared.generated.resources.github_token_settings
import homesafe.shared.generated.resources.settings_refresh
import org.jetbrains.compose.resources.StringResource
import org.jetbrains.compose.resources.pluralStringResource
import org.jetbrains.compose.resources.stringResource

private val PageMaxWidth = 680.dp
private val WaitingRowSurface = Color(0xFF1F1E1C)
private val DangerTextColor = Color(0xFFFFB4AB)
private const val STEP_ONE_NUMBER = "1"
private const val STEP_TWO_NUMBER = "2"

private enum class InboxFilter {
    ALL,
    NEEDS_REPLY,
    ISSUES,
    DISCUSSIONS,
    PRS,
}

/** Provided by hosts with a background scheduler and a device-local secret store. */
@Composable
internal expect fun githubLauncher(): (() -> Unit)?

@Composable
internal fun GitHubEntry(modifier: Modifier = Modifier) {
    githubLauncher()?.let { open ->
        SettingsGroup(modifier) {
            SettingsNavRow(
                icon = GitHubDiscussionIcon,
                title = stringResource(Res.string.github_title),
                summary = stringResource(Res.string.github_summary),
                onClick = open,
            )
        }
    }
}

@Immutable
internal data class GitHubState(
    val connected: Boolean = false,
    val inbox: Inbox? = null,
    val thread: Question? = null,
    val viewerLogin: String? = null,
    val busy: Boolean = false,
    val alerts: Boolean = true,
    val muted: Boolean = false,
    val allowed: Boolean = true,
    val error: StringResource? = null,
    val sentId: String? = null,
    /** Claude's suggested replies, by thread id. */
    val drafts: Map<String, ReplyDraft> = emptyMap(),
    val draftsOn: Boolean = true,
    val drafting: Boolean = false,
    val draftError: UiText? = null,
    /** Whether there is a Claude key to draft with, from the signed-in app or kept here. */
    val canDraft: Boolean = false,
    /** Whether this phone keeps a Claude key of its own for drafts. */
    val hasDraftKey: Boolean = false,
) {
    val resolvedViewerLogin: String? get() = viewerLogin ?: inbox?.viewer?.login
}

internal interface GitHubActions {
    fun close()
    fun refresh()
    fun connect(token: String)
    fun disconnect()
    fun enable(on: Boolean)
    fun allow()
    fun open(question: Question)
    fun reply(body: String, reviewId: String?)
    fun redraft()
    fun enableDrafts(on: Boolean)
    fun saveDraftKey(key: String?)
}

@Composable
internal fun GitHubScreen(
    state: GitHubState,
    actions: GitHubActions,
    modifier: Modifier = Modifier,
) {
    when {
        state.thread != null -> GitHubThreadView(
            question = state.thread,
            state = state,
            actions = actions,
            modifier = modifier,
        )

        !state.connected -> GitHubConnectView(
            busy = state.busy,
            error = state.error,
            onBack = actions::close,
            onConnect = actions::connect,
            modifier = modifier,
        )

        else -> GitHubInboxView(
            state = state,
            actions = actions,
            modifier = modifier,
        )
    }
}

@Composable
internal fun questionLabel(question: Question): String {
    if (question.contributors) return stringResource(Res.string.github_contributor_label, question.number)
    val label = when (question.kind) {
        "Discussion" -> Res.string.github_discussion
        "PullRequest" -> Res.string.github_pr
        else -> Res.string.github_issue
    }
    return stringResource(label, question.number)
}

@Composable
internal fun kindShortLabel(kind: String): String = when (kind) {
    "Discussion" -> stringResource(Res.string.github_kind_discussion)
    "PullRequest" -> stringResource(Res.string.github_kind_pr)
    else -> stringResource(Res.string.github_kind_issue)
}

internal fun kindIcon(kind: String): ImageVector = when (kind) {
    "Discussion" -> GitHubDiscussionIcon
    "PullRequest" -> GitHubPullRequestIcon
    else -> GitHubIssueIcon
}

@Composable
internal fun kindAccentColor(kind: String): Color {
    val extra = LocalFrigateExtraColors.current
    return when (kind) {
        "Discussion" -> extra.animalsMarker
        "PullRequest" -> extra.vehiclesMarker
        else -> MaterialTheme.colorScheme.primary
    }
}

@Composable
internal fun TonalCircleIconButton(
    onClick: () -> Unit,
    enabled: Boolean,
    contentDescription: String,
    icon: ImageVector,
    modifier: Modifier = Modifier,
    badge: Boolean = false,
) {
    Box(modifier = modifier) {
        Surface(
            onClick = onClick,
            enabled = enabled,
            shape = CircleShape,
            color = MaterialTheme.colorScheme.surfaceContainer,
            border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.4f)),
            modifier = Modifier.size(38.dp),
        ) {
            Box(contentAlignment = Alignment.Center) {
                Icon(
                    imageVector = icon,
                    contentDescription = contentDescription,
                    tint = if (enabled) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.45f),
                    modifier = Modifier.size(18.dp),
                )
            }
        }
        if (badge) {
            Box(
                modifier = Modifier
                    .align(Alignment.TopEnd)
                    .size(9.dp)
                    .clip(CircleShape)
                    .background(MaterialTheme.colorScheme.error)
                    .border(1.5.dp, MaterialTheme.colorScheme.background, CircleShape),
            )
        }
    }
}

@Composable
internal fun InlinePill(
    text: String,
    containerColor: Color,
    contentColor: Color,
    modifier: Modifier = Modifier,
    leadingIcon: ImageVector? = null,
    monospace: Boolean = false,
) {
    Surface(
        modifier = modifier,
        shape = CircleShape,
        color = containerColor,
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            if (leadingIcon != null) {
                Icon(
                    imageVector = leadingIcon,
                    contentDescription = null,
                    tint = contentColor,
                    modifier = Modifier.size(12.dp),
                )
            }
            Text(
                text = text,
                style = MaterialTheme.typography.labelSmall.copy(
                    fontFamily = if (monospace) FontFamily.Monospace else MaterialTheme.typography.labelSmall.fontFamily,
                    letterSpacing = 0.sp,
                ),
                color = contentColor,
                maxLines = 1,
            )
        }
    }
}

@Composable
private fun GitHubInboxView(
    state: GitHubState,
    actions: GitHubActions,
    modifier: Modifier = Modifier,
    nowEpochSeconds: Long? = null,
) {
    var filter by rememberSaveable { mutableStateOf(InboxFilter.ALL) }
    var showAlertsSheet by rememberSaveable { mutableStateOf(false) }
    val viewerLogin = state.resolvedViewerLogin
    val uri = LocalUriHandler.current
    val allQuestions = remember(state.inbox) { state.inbox?.questions.orEmpty() }
    val needsReplyCount = remember(allQuestions, viewerLogin) { allQuestions.count { it.needsReply(viewerLogin) } }
    val filtered = remember(allQuestions, filter, viewerLogin) {
        when (filter) {
            InboxFilter.ALL -> allQuestions
            InboxFilter.NEEDS_REPLY -> allQuestions.filter { it.needsReply(viewerLogin) }
            InboxFilter.ISSUES -> allQuestions.filter { it.kind == "Issue" }
            InboxFilter.DISCUSSIONS -> allQuestions.filter { it.kind == "Discussion" }
            InboxFilter.PRS -> allQuestions.filter { it.kind == "PullRequest" }
        }
    }
    val waiting = remember(filtered, viewerLogin) { filtered.filter { it.needsReply(viewerLogin) } }
    val caughtUp = remember(filtered, viewerLogin) { filtered.filterNot { it.needsReply(viewerLogin) } }
    val hasAlertWarning = state.alerts && (state.muted || !state.allowed)

    Box(modifier = modifier.fillMaxSize()) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .background(MaterialTheme.colorScheme.background)
                .navigationBarsPadding(),
        ) {
            InboxTopBar(
                viewerLogin = viewerLogin,
                alertsOn = state.alerts && !hasAlertWarning,
                hasAlertWarning = hasAlertWarning,
                busy = state.busy,
                onBack = actions::close,
                onRefresh = actions::refresh,
                onOpenSettings = { showAlertsSheet = true },
            )
            if (state.busy) {
                LinearProgressIndicator(
                    modifier = Modifier.fillMaxWidth(),
                    color = MaterialTheme.colorScheme.primary,
                    trackColor = MaterialTheme.colorScheme.surfaceContainer,
                )
            }
            if (state.inbox != null) {
                InboxFilterRail(
                    selected = filter,
                    totalCount = allQuestions.size,
                    needsReplyCount = needsReplyCount,
                    onSelect = { filter = it },
                )
            }
            Box(modifier = Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.TopCenter) {
                LazyColumn(
                    modifier = Modifier.fillMaxSize().widthIn(max = PageMaxWidth),
                    contentPadding = PaddingValues(horizontal = 16.dp, vertical = 6.dp),
                    verticalArrangement = Arrangement.spacedBy(3.dp),
                ) {
                    state.error?.let { err ->
                        item(key = "error") {
                            StatusBannerCard(
                                message = stringResource(err),
                                isError = true,
                                actionLabel = if (state.inbox == null && !state.busy) stringResource(Res.string.github_disconnect) else null,
                                onAction = actions::disconnect,
                            )
                        }
                    }
                    if (state.inbox != null && state.inbox.contributorDiscussions == null && viewerLogin == "aglose") {
                        item(key = "contributor_access") {
                            StatusBannerCard(
                                message = stringResource(Res.string.github_contributor_access),
                                isError = false,
                                actionLabel = stringResource(Res.string.github_token_settings),
                                onAction = { uri.openUri("https://github.com/settings/personal-access-tokens") },
                            )
                        }
                    }
                    if (state.alerts && state.muted) {
                        item(key = "muted") {
                            StatusBannerCard(message = stringResource(Res.string.github_muted), isError = false)
                        }
                    }
                    if (state.alerts && !state.allowed) {
                        item(key = "allow") {
                            StatusBannerCard(
                                message = stringResource(Res.string.github_interval),
                                isError = false,
                                actionLabel = stringResource(Res.string.github_allow),
                                onAction = actions::allow,
                            )
                        }
                    }
                    if (state.inbox != null) {
                        if (waiting.isNotEmpty()) {
                            item(key = "header_waiting") {
                                InboxSectionHeader(
                                    title = stringResource(Res.string.github_section_waiting),
                                    countLabel = pluralStringResource(Res.plurals.github_active_count, waiting.size, waiting.size),
                                )
                            }
                            itemsIndexed(waiting, key = { _, q -> "w:${q.id}" }) { index, question ->
                                InboxThreadRow(
                                    question = question,
                                    viewerLogin = viewerLogin,
                                    needsReply = true,
                                    drafted = state.draftsOn && state.drafts.draftFor(question, viewerLogin) != null,
                                    shape = segmentedCardShape(index, waiting.size),
                                    nowEpochSeconds = nowEpochSeconds,
                                    onClick = { actions.open(question) },
                                )
                            }
                        }
                        if (caughtUp.isNotEmpty()) {
                            item(key = "header_caught_up") {
                                InboxSectionHeader(
                                    title = stringResource(Res.string.github_section_caught_up),
                                    countLabel = pluralStringResource(Res.plurals.github_recent_count, caughtUp.size, caughtUp.size),
                                    topPadding = if (waiting.isNotEmpty()) 14.dp else 4.dp,
                                )
                            }
                            itemsIndexed(caughtUp, key = { _, q -> "c:${q.id}" }) { index, question ->
                                InboxThreadRow(
                                    question = question,
                                    viewerLogin = viewerLogin,
                                    needsReply = false,
                                    drafted = false,
                                    shape = segmentedCardShape(index, caughtUp.size),
                                    nowEpochSeconds = nowEpochSeconds,
                                    onClick = { actions.open(question) },
                                )
                            }
                        }
                        if (filtered.isEmpty()) {
                            item(key = "empty") {
                                Text(
                                    text = stringResource(if (allQuestions.isEmpty()) Res.string.github_empty else Res.string.github_empty_filter),
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    modifier = Modifier.padding(horizontal = 4.dp, vertical = 20.dp),
                                )
                            }
                        }
                    }
                    item(key = "footer_space") { Spacer(Modifier.height(16.dp)) }
                }
            }
        }

        if (showAlertsSheet) {
            GitHubAlertsSheet(
                state = state,
                onDismiss = { showAlertsSheet = false },
                onEnable = actions::enable,
                onEnableDrafts = actions::enableDrafts,
                onSaveDraftKey = actions::saveDraftKey,
                onAllow = actions::allow,
                onDisconnect = {
                    showAlertsSheet = false
                    actions.disconnect()
                },
            )
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun GitHubAlertsSheet(
    state: GitHubState,
    onDismiss: () -> Unit,
    onEnable: (Boolean) -> Unit,
    onEnableDrafts: (Boolean) -> Unit,
    onSaveDraftKey: (String?) -> Unit,
    onAllow: () -> Unit,
    onDisconnect: () -> Unit,
) {
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = MaterialTheme.colorScheme.surfaceContainer,
    ) {
        AlertsSheetContent(
            state = state,
            onEnable = onEnable,
            onEnableDrafts = onEnableDrafts,
            onSaveDraftKey = onSaveDraftKey,
            onAllow = onAllow,
            onDisconnect = onDisconnect,
        )
    }
}

@Composable
private fun InboxTopBar(
    viewerLogin: String?,
    alertsOn: Boolean,
    hasAlertWarning: Boolean,
    busy: Boolean,
    onBack: () -> Unit,
    onRefresh: () -> Unit,
    onOpenSettings: () -> Unit,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .statusBarsPadding()
            .padding(horizontal = 12.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        IconButton(onClick = onBack) {
            Icon(
                imageVector = Icons.AutoMirrored.Filled.ArrowBack,
                contentDescription = stringResource(Res.string.common_back),
                tint = MaterialTheme.colorScheme.primary,
            )
        }
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = stringResource(Res.string.github_repo_short),
                style = MaterialTheme.typography.headlineSmall,
                color = LocalFrigateExtraColors.current.textPrimary,
                maxLines = 1,
            )
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                if (alertsOn) {
                    PulsingDot(color = MaterialTheme.colorScheme.secondary, size = 7.dp)
                } else {
                    Box(
                        modifier = Modifier
                            .size(7.dp)
                            .clip(CircleShape)
                            .background(MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.5f)),
                    )
                }
                val statusText = when {
                    viewerLogin == null -> stringResource(Res.string.github_repo)
                    alertsOn -> stringResource(Res.string.github_alerts_on, viewerLogin)
                    else -> stringResource(Res.string.github_alerts_paused, viewerLogin)
                }
                Text(
                    text = statusText,
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
        TonalCircleIconButton(
            onClick = onRefresh,
            enabled = !busy,
            contentDescription = stringResource(Res.string.settings_refresh),
            icon = Icons.Filled.Refresh,
        )
        TonalCircleIconButton(
            onClick = onOpenSettings,
            enabled = true,
            contentDescription = stringResource(Res.string.github_settings_desc),
            icon = Icons.Filled.NotificationsActive,
            badge = hasAlertWarning,
        )
    }
}

@Composable
private fun InboxFilterRail(
    selected: InboxFilter,
    totalCount: Int,
    needsReplyCount: Int,
    onSelect: (InboxFilter) -> Unit,
) {
    val entries = listOf(
        Triple(InboxFilter.ALL, Res.string.github_filter_all, totalCount),
        Triple(InboxFilter.NEEDS_REPLY, Res.string.github_filter_needs_reply, needsReplyCount),
        Triple(InboxFilter.ISSUES, Res.string.github_filter_issues, null),
        Triple(InboxFilter.DISCUSSIONS, Res.string.github_filter_discussions, null),
        Triple(InboxFilter.PRS, Res.string.github_filter_prs, null),
    )
    LazyRow(
        modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
        contentPadding = PaddingValues(horizontal = 16.dp),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        items(entries, key = { it.first.name }) { (filter, labelRes, count) ->
            val isSelected = filter == selected
            Surface(
                onClick = { onSelect(filter) },
                shape = CircleShape,
                color = if (isSelected) {
                    MaterialTheme.colorScheme.primary.copy(alpha = 0.18f)
                } else {
                    MaterialTheme.colorScheme.surface
                },
                border = BorderStroke(
                    width = 1.dp,
                    color = if (isSelected) {
                        MaterialTheme.colorScheme.primary.copy(alpha = 0.48f)
                    } else {
                        MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.36f)
                    },
                ),
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 13.dp, vertical = 7.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Text(
                        text = stringResource(labelRes),
                        style = MaterialTheme.typography.labelMedium.copy(
                            fontWeight = if (isSelected) FontWeight.SemiBold else FontWeight.Medium,
                        ),
                        color = if (isSelected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    if (count != null) {
                        Surface(
                            shape = CircleShape,
                            color = if (isSelected) {
                                MaterialTheme.colorScheme.primary
                            } else {
                                MaterialTheme.colorScheme.surfaceContainerHigh
                            },
                        ) {
                            Text(
                                text = count.toString(),
                                style = MaterialTheme.typography.labelSmall.copy(letterSpacing = 0.sp),
                                color = if (isSelected) {
                                    MaterialTheme.colorScheme.onPrimary
                                } else {
                                    MaterialTheme.colorScheme.onSurfaceVariant
                                },
                                modifier = Modifier.padding(horizontal = 6.dp, vertical = 1.dp),
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun InboxSectionHeader(
    title: String,
    countLabel: String,
    topPadding: Dp = 4.dp,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(start = 4.dp, end = 4.dp, top = topPadding, bottom = 6.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            text = title,
            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Text(
            text = countLabel,
            style = MaterialTheme.typography.labelSmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.72f),
        )
    }
}

@Composable
private fun InboxThreadRow(
    question: Question,
    viewerLogin: String?,
    needsReply: Boolean,
    drafted: Boolean,
    shape: RoundedCornerShape,
    nowEpochSeconds: Long?,
    onClick: () -> Unit,
) {
    val extra = LocalFrigateExtraColors.current
    val accent = kindAccentColor(question.kind)
    val latest = question.latestPost
    val snippet = inboxSnippet(question, latest, viewerLogin)
    val replyCount = question.replyCount
    val authorText = question.author?.login?.let { stringResource(Res.string.github_handle, it) }
        ?: stringResource(Res.string.github_deleted)

    Surface(
        modifier = Modifier.fillMaxWidth().clip(shape).clickable(onClick = onClick),
        shape = shape,
        color = if (needsReply) WaitingRowSurface else MaterialTheme.colorScheme.surface,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.34f)),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 13.dp),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
            verticalAlignment = Alignment.Top,
        ) {
            Box(modifier = Modifier.padding(top = 2.dp)) {
                Box(
                    modifier = Modifier
                        .size(34.dp)
                        .clip(RoundedCornerShape(11.dp))
                        .background(accent.copy(alpha = 0.15f)),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = kindIcon(question.kind),
                        contentDescription = null,
                        tint = accent,
                        modifier = Modifier.size(18.dp),
                    )
                }
                if (needsReply) {
                    Box(
                        modifier = Modifier
                            .align(Alignment.TopEnd)
                            .offset(x = 2.dp, y = (-2).dp)
                            .size(9.dp)
                            .clip(CircleShape)
                            .background(MaterialTheme.colorScheme.primary)
                            .border(1.5.dp, WaitingRowSurface, CircleShape),
                    )
                }
            }
            Column(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Text(
                        text = if (question.contributors) questionLabel(question) else stringResource(Res.string.github_number, question.number),
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontFamily = FontFamily.Monospace,
                            letterSpacing = 0.sp,
                        ),
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    Text(
                        text = authorText,
                        style = MaterialTheme.typography.labelSmall.copy(letterSpacing = 0.sp),
                        color = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.78f),
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                    Text(
                        text = relativeTimeLabel(latest.createdAt, nowEpochSeconds),
                        style = MaterialTheme.typography.labelSmall.copy(letterSpacing = 0.sp),
                        color = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.78f),
                    )
                }
                Text(
                    text = question.title,
                    style = MaterialTheme.typography.titleMedium.copy(fontSize = 15.sp, lineHeight = 20.sp),
                    color = extra.textPrimary,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
                if (snippet.isNotBlank()) {
                    Text(
                        text = snippet,
                        style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.Normal),
                        color = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.78f),
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                Row(
                    modifier = Modifier.padding(top = 2.dp),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    when {
                        !needsReply && viewerLogin != null -> InlinePill(
                            text = stringResource(Res.string.github_badge_replied),
                            containerColor = MaterialTheme.colorScheme.secondary.copy(alpha = 0.16f),
                            contentColor = MaterialTheme.colorScheme.secondary,
                            leadingIcon = Icons.Filled.Check,
                        )

                        question.kind == "PullRequest" && question.reviewThreads.nodes.isNotEmpty() -> InlinePill(
                            text = stringResource(Res.string.github_badge_code_review),
                            containerColor = extra.vehiclesMarker.copy(alpha = 0.16f),
                            contentColor = extra.vehiclesMarker,
                        )

                        else -> InlinePill(
                            text = kindShortLabel(question.kind),
                            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh,
                            contentColor = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    if (replyCount > 0) {
                        InlinePill(
                            text = replyCount.toString(),
                            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh,
                            contentColor = MaterialTheme.colorScheme.onSurfaceVariant,
                            leadingIcon = GitHubCommentIcon,
                        )
                    }
                    if (drafted) {
                        InlinePill(
                            text = stringResource(Res.string.github_badge_draft),
                            containerColor = MaterialTheme.colorScheme.primary.copy(alpha = 0.16f),
                            contentColor = MaterialTheme.colorScheme.primary,
                            leadingIcon = Icons.Outlined.AutoAwesome,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun inboxSnippet(question: Question, latest: Post, viewerLogin: String?): String {
    val clean = remember(latest.bodyText, question.bodyText) {
        collapseSnippet(latest.bodyText.ifBlank { question.bodyText })
    }
    if (clean.isBlank()) return ""
    val review = question.latestReviewThread()
    return when {
        review != null -> stringResource(
            Res.string.github_snippet_review,
            latest.author?.login ?: stringResource(Res.string.github_deleted),
            review.locationLabel(),
            clean,
        )

        viewerLogin != null && latest.author?.login == viewerLogin -> stringResource(Res.string.github_snippet_you, clean)

        else -> clean
    }
}

@Composable
private fun StatusBannerCard(
    message: String,
    isError: Boolean,
    actionLabel: String? = null,
    onAction: (() -> Unit)? = null,
) {
    Surface(
        modifier = Modifier.fillMaxWidth().padding(bottom = 10.dp),
        shape = RoundedCornerShape(16.dp),
        color = if (isError) MaterialTheme.colorScheme.error.copy(alpha = 0.14f) else MaterialTheme.colorScheme.surfaceContainerHigh,
        border = BorderStroke(
            width = 1.dp,
            color = if (isError) MaterialTheme.colorScheme.error.copy(alpha = 0.4f) else MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.35f),
        ),
    ) {
        Column(
            modifier = Modifier.padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Text(
                text = message,
                style = MaterialTheme.typography.labelMedium,
                color = if (isError) DangerTextColor else MaterialTheme.colorScheme.onSurface,
            )
            if (actionLabel != null && onAction != null) {
                OutlinedButton(onClick = onAction) { Text(actionLabel) }
            }
        }
    }
}

@Composable
private fun AlertsSheetContent(
    state: GitHubState,
    onEnable: (Boolean) -> Unit,
    onEnableDrafts: (Boolean) -> Unit,
    onSaveDraftKey: (String?) -> Unit,
    onAllow: () -> Unit,
    onDisconnect: () -> Unit,
) {
    val viewerLogin = state.resolvedViewerLogin
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .imePadding()
            .verticalScroll(rememberScrollState())
            .navigationBarsPadding()
            .padding(horizontal = 20.dp)
            .padding(bottom = 24.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = stringResource(Res.string.github_alerts_sheet_title),
                    style = MaterialTheme.typography.titleLarge,
                    color = LocalFrigateExtraColors.current.textPrimary,
                )
                Text(
                    text = viewerLogin?.let { stringResource(Res.string.github_alerts_sheet_sub, it) }
                        ?: stringResource(Res.string.github_repo),
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            InlinePill(
                text = stringResource(Res.string.github_keystore_badge),
                containerColor = MaterialTheme.colorScheme.secondary.copy(alpha = 0.16f),
                contentColor = MaterialTheme.colorScheme.secondary,
                leadingIcon = Icons.Filled.Lock,
            )
        }

        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(18.dp),
            color = MaterialTheme.colorScheme.surface,
            border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.35f)),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 13.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Text(
                        text = stringResource(Res.string.github_notifications),
                        style = MaterialTheme.typography.labelLarge,
                        color = MaterialTheme.colorScheme.onSurface,
                    )
                    Text(
                        text = stringResource(Res.string.github_interval),
                        style = MaterialTheme.typography.labelSmall.copy(letterSpacing = 0.sp),
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                Switch(
                    checked = state.alerts,
                    onCheckedChange = onEnable,
                    enabled = !state.busy && state.inbox != null,
                )
            }
        }

        if (state.alerts && state.muted) {
            Text(
                text = stringResource(Res.string.github_muted),
                style = MaterialTheme.typography.labelMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        if (state.alerts && !state.allowed) {
            OutlinedButton(onClick = onAllow, modifier = Modifier.fillMaxWidth()) {
                Text(stringResource(Res.string.github_allow))
            }
        }

        DraftSettingsCard(
            on = state.draftsOn,
            canDraft = state.canDraft,
            hasKey = state.hasDraftKey,
            error = state.draftError?.resolve(),
            onEnable = onEnableDrafts,
            onSaveKey = onSaveDraftKey,
        )

        Surface(
            onClick = onDisconnect,
            enabled = !state.busy,
            shape = RoundedCornerShape(14.dp),
            color = MaterialTheme.colorScheme.error.copy(alpha = 0.14f),
            border = BorderStroke(1.dp, MaterialTheme.colorScheme.error.copy(alpha = 0.36f)),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Box(
                modifier = Modifier.fillMaxWidth().padding(vertical = 12.dp),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = stringResource(Res.string.github_disconnect),
                    style = MaterialTheme.typography.labelLarge,
                    color = DangerTextColor,
                )
            }
        }
    }
}

@Composable
private fun DraftSettingsCard(
    on: Boolean,
    canDraft: Boolean,
    hasKey: Boolean,
    error: String?,
    onEnable: (Boolean) -> Unit,
    onSaveKey: (String?) -> Unit,
) {
    var key by remember { mutableStateOf("") }
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(18.dp),
        color = MaterialTheme.colorScheme.surface,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.35f)),
    ) {
        Column(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 13.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Text(
                        text = stringResource(Res.string.github_drafts),
                        style = MaterialTheme.typography.labelLarge,
                        color = MaterialTheme.colorScheme.onSurface,
                    )
                    Text(
                        text = stringResource(Res.string.github_drafts_summary),
                        style = MaterialTheme.typography.labelSmall.copy(letterSpacing = 0.sp),
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                Switch(checked = on, onCheckedChange = onEnable)
            }
            if (on) {
                Text(
                    text = error ?: stringResource(
                        when {
                            hasKey -> Res.string.github_draft_key_saved
                            canDraft -> Res.string.github_draft_key_borrowed
                            else -> Res.string.github_draft_key_missing
                        },
                    ),
                    style = MaterialTheme.typography.labelMedium,
                    color = if (error != null) DangerTextColor else MaterialTheme.colorScheme.onSurfaceVariant,
                )
                if (hasKey) {
                    OutlinedButton(onClick = { onSaveKey(null) }, modifier = Modifier.fillMaxWidth()) {
                        Text(stringResource(Res.string.github_draft_key_remove))
                    }
                } else {
                    OutlinedTextField(
                        value = key,
                        onValueChange = { key = it.trim() },
                        modifier = Modifier.fillMaxWidth(),
                        label = { Text(stringResource(Res.string.github_draft_key)) },
                        shape = RoundedCornerShape(14.dp),
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                        visualTransformation = PasswordVisualTransformation(),
                        singleLine = true,
                        trailingIcon = {
                            TextButton(
                                onClick = {
                                    onSaveKey(key)
                                    key = ""
                                },
                                enabled = key.isNotEmpty(),
                            ) {
                                Text(stringResource(Res.string.github_draft_key_save))
                            }
                        },
                    )
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun GitHubConnectView(
    busy: Boolean,
    error: StringResource?,
    onBack: () -> Unit,
    onConnect: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    // Never save a token in the Activity state bundle.
    var token by remember { mutableStateOf("") }
    var showToken by remember { mutableStateOf(false) }
    val uri = LocalUriHandler.current
    val clipboard = LocalClipboardManager.current

    Column(
        modifier = modifier
            .fillMaxSize()
            .background(MaterialTheme.colorScheme.background)
            .imePadding()
            .navigationBarsPadding(),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .statusBarsPadding()
                .padding(horizontal = 12.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(onClick = onBack) {
                Icon(
                    imageVector = Icons.AutoMirrored.Filled.ArrowBack,
                    contentDescription = stringResource(Res.string.common_back),
                    tint = MaterialTheme.colorScheme.primary,
                )
            }
            Text(
                text = stringResource(Res.string.github_repo),
                style = MaterialTheme.typography.labelLarge,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.weight(1f),
            )
        }
        if (busy) {
            LinearProgressIndicator(
                modifier = Modifier.fillMaxWidth(),
                color = MaterialTheme.colorScheme.primary,
                trackColor = MaterialTheme.colorScheme.surfaceContainer,
            )
        }
        Box(modifier = Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.TopCenter) {
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .widthIn(max = PageMaxWidth)
                    .verticalScroll(rememberScrollState())
                    .padding(horizontal = 18.dp, vertical = 8.dp),
                verticalArrangement = Arrangement.spacedBy(14.dp),
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(
                        text = stringResource(Res.string.github_setup),
                        style = MaterialTheme.typography.headlineMedium,
                        color = LocalFrigateExtraColors.current.textPrimary,
                    )
                    Text(
                        text = stringResource(Res.string.github_setup_subtitle),
                        style = MaterialTheme.typography.bodyMedium.copy(fontSize = 14.5.sp, lineHeight = 21.sp),
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }

                error?.let { err ->
                    StatusBannerCard(message = stringResource(err), isError = true)
                }

                SetupStepCard(stepNumber = STEP_ONE_NUMBER, title = stringResource(Res.string.github_step_one)) {
                    Text(
                        text = stringResource(Res.string.github_instructions),
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        InlinePill(
                            text = stringResource(Res.string.github_perm_repo),
                            containerColor = MaterialTheme.colorScheme.secondary.copy(alpha = 0.16f),
                            contentColor = MaterialTheme.colorScheme.secondary,
                            monospace = true,
                        )
                        InlinePill(
                            text = stringResource(Res.string.github_perm_issues),
                            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh,
                            contentColor = MaterialTheme.colorScheme.onSurface,
                        )
                        InlinePill(
                            text = stringResource(Res.string.github_perm_discussions),
                            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh,
                            contentColor = MaterialTheme.colorScheme.onSurface,
                        )
                        InlinePill(
                            text = stringResource(Res.string.github_perm_prs),
                            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh,
                            contentColor = MaterialTheme.colorScheme.onSurface,
                        )
                    }
                    FilledTonalButton(
                        onClick = { uri.openUri(TOKEN_URL) },
                        enabled = !busy,
                        modifier = Modifier.fillMaxWidth(),
                        shape = CircleShape,
                        colors = ButtonDefaults.filledTonalButtonColors(
                            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh,
                            contentColor = LocalFrigateExtraColors.current.textPrimary,
                        ),
                    ) {
                        Icon(
                            imageVector = Icons.AutoMirrored.Filled.OpenInNew,
                            contentDescription = null,
                            modifier = Modifier.size(16.dp),
                        )
                        Spacer(Modifier.size(8.dp))
                        Text(stringResource(Res.string.github_generate))
                    }
                }

                SetupStepCard(stepNumber = STEP_TWO_NUMBER, title = stringResource(Res.string.github_step_two)) {
                    OutlinedTextField(
                        value = token,
                        onValueChange = { token = it.trim() },
                        modifier = Modifier.fillMaxWidth(),
                        label = { Text(stringResource(Res.string.github_token)) },
                        shape = RoundedCornerShape(14.dp),
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                        visualTransformation = if (showToken) VisualTransformation.None else PasswordVisualTransformation(),
                        singleLine = true,
                        enabled = !busy,
                        trailingIcon = {
                            if (token.isEmpty()) {
                                TextButton(
                                    onClick = {
                                        clipboard.getText()?.text?.trim()?.takeIf { it.isNotEmpty() }?.let { token = it }
                                    },
                                    enabled = !busy,
                                ) {
                                    Icon(
                                        imageVector = Icons.Filled.ContentPaste,
                                        contentDescription = null,
                                        modifier = Modifier.size(16.dp),
                                    )
                                    Spacer(Modifier.size(4.dp))
                                    Text(stringResource(Res.string.github_paste))
                                }
                            } else {
                                IconButton(onClick = { showToken = !showToken }, enabled = !busy) {
                                    Icon(
                                        imageVector = if (showToken) Icons.Filled.VisibilityOff else Icons.Filled.Visibility,
                                        contentDescription = stringResource(
                                            if (showToken) Res.string.github_hide_token else Res.string.github_show_token,
                                        ),
                                    )
                                }
                            }
                        },
                    )
                    Row(
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalAlignment = Alignment.Top,
                    ) {
                        Icon(
                            imageVector = Icons.Filled.Lock,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.secondary,
                            modifier = Modifier.padding(top = 2.dp).size(15.dp),
                        )
                        Text(
                            text = stringResource(Res.string.github_private),
                            style = MaterialTheme.typography.labelSmall.copy(letterSpacing = 0.sp),
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    Button(
                        onClick = { onConnect(token) },
                        enabled = token.isNotBlank() && !busy,
                        modifier = Modifier.fillMaxWidth(),
                        shape = CircleShape,
                    ) {
                        Text(stringResource(Res.string.github_connect))
                    }
                }
                Spacer(Modifier.height(12.dp))
            }
        }
    }
}

@Composable
private fun SetupStepCard(
    stepNumber: String,
    title: String,
    content: @Composable () -> Unit,
) {
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(20.dp),
        color = MaterialTheme.colorScheme.surface,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.36f)),
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Box(
                    modifier = Modifier
                        .size(26.dp)
                        .clip(CircleShape)
                        .background(MaterialTheme.colorScheme.primary.copy(alpha = 0.16f)),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        text = stepNumber,
                        style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.Bold),
                        color = MaterialTheme.colorScheme.primary,
                    )
                }
                Text(
                    text = title,
                    style = MaterialTheme.typography.titleMedium,
                    color = LocalFrigateExtraColors.current.textPrimary,
                )
            }
            content()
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
    override fun redraft() = Unit
    override fun enableDrafts(on: Boolean) = Unit
    override fun saveDraftKey(key: String?) = Unit
}

private const val PREVIEW_NOW_EPOCH = 1_798_372_800L // 2026-12-27T12:00:00Z

private val sampleIssue = Question(
    id = "q1",
    number = 1582,
    title = "Accessibility nodes report inverted bounds (top > bottom) for clipped scrolled views",
    createdAt = "2026-12-27T11:46:00Z",
    author = Author("uiliugang"),
    bodyText = "When inspecting a scrolled `LazyColumn` with `adb shell apksim nodes`, clipped rows behind the top app bar report `top > bottom`. Should `View.getGlobalVisibleRect` clamp them?",
    comments = Nodes(
        nodes = listOf(
            Post(
                id = "c1",
                createdAt = "2026-12-27T11:49:00Z",
                author = Author("uiliugang"),
                bodyText = "@aglose, should clipped rows be marked offscreen in headless mode too?",
            ),
        ),
        totalCount = 1,
    ),
    kind = "Issue",
)

private val sampleDiscussion = Question(
    id = "d1",
    number = 1579,
    title = "Best way to record a golden screenshot diff in GitHub Actions without a Mac runner?",
    createdAt = "2026-12-27T11:00:00Z",
    author = Author("marta_k"),
    bodyText = "We moved our Compose UI tests onto the Linux Docker image. Do font metrics match Apple Silicon or should baselines be generated in Docker?",
    comments = Nodes(
        nodes = listOf(
            Post(
                id = "dc1",
                createdAt = "2026-12-27T11:18:00Z",
                author = Author("npatel"),
                bodyText = "Generating baselines in the same Linux image fixed subtle 1px kerning drift for us.",
                replies = Nodes(
                    nodes = listOf(
                        Post(
                            id = "dr1",
                            createdAt = "2026-12-27T11:31:00Z",
                            author = Author("marta_k"),
                            bodyText = "Good to know! Is there an official Docker tag pinned for deterministic font rendering?",
                        ),
                    ),
                    totalCount = 1,
                ),
            ),
        ),
        totalCount = 1,
    ),
    kind = "Discussion",
)

private val sampleContributorDiscussion = sampleDiscussion.copy(id = "private", number = 1, contributors = true)

private val sampleAnsweredIssue = Question(
    id = "q2",
    number = 1531,
    title = "Is there a specific reason the runtime is written in Java and not Kotlin?",
    createdAt = "2026-12-26T14:26:00Z",
    author = Author("FagundesCristianoF"),
    bodyText = "Curious why `runtime/` is pure Java when Android projects mostly use Kotlin.",
    comments = Nodes(
        nodes = listOf(
            Post(
                id = "c2",
                createdAt = "2026-12-26T16:45:00Z",
                author = Author("aglose"),
                bodyText = "The shared classpath, startup performance and simple build are the big ones. Java avoids loading extra Kotlin stdlib classes on startup.",
            ),
        ),
        totalCount = 1,
    ),
    kind = "Issue",
)

private val sampleReviewPost = Post(
    id = "rc1",
    createdAt = "2026-12-27T11:28:00Z",
    author = Author("misahot"),
    bodyText = "If the scroll settles early and `Choreographer` has no callbacks queued, does this still burn the full 180ms wait?",
)

private val sampleReviewThread = ReviewThread(
    id = "rt-window-12",
    path = "runtime/Window.java",
    line = 12,
    comments = Nodes(listOf(sampleReviewPost), totalCount = 1),
)

private val samplePr = Question(
    id = "pr1",
    number = 1587,
    title = "Give real-time crawl drags enough settle time to finish scrolling",
    createdAt = "2026-12-27T11:05:00Z",
    author = Author("aglose"),
    bodyText = "Extends the post-drag settle window during real-time crawls so fling decelerations finish before the next accessibility dump.",
    comments = Nodes(),
    kind = "PullRequest",
    reviewThreads = Nodes(listOf(sampleReviewThread), totalCount = 1),
)

private val sampleDraft = ReplyDraft(
    postId = "c1",
    text = "Great catch, and thanks for the clear trace. Collapsing those to `[0,0,0,0]` and marking them `offscreen` sounds right. I see #1583 is already open for this, so I'll follow up there.",
)

@Preview(name = "GitHub draft reply", widthDp = 412, heightDp = 915)
@Composable
private fun GitHubDraftReplyPreview() {
    FrigatePreview {
        GitHubThreadView(
            question = sampleIssue,
            state = GitHubState(connected = true, thread = sampleIssue, viewerLogin = "aglose", drafts = mapOf(sampleIssue.id to sampleDraft), canDraft = true),
            actions = PreviewActions,
            nowEpochSeconds = PREVIEW_NOW_EPOCH,
        )
    }
}

@Preview(name = "GitHub drafting", widthDp = 412, heightDp = 915)
@Composable
private fun GitHubDraftingPreview() {
    FrigatePreview {
        GitHubThreadView(
            question = sampleIssue,
            state = GitHubState(connected = true, thread = sampleIssue, viewerLogin = "aglose", drafting = true, canDraft = true),
            actions = PreviewActions,
            nowEpochSeconds = PREVIEW_NOW_EPOCH,
        )
    }
}

@Preview(name = "GitHub alert settings", widthDp = 412, heightDp = 760)
@Composable
private fun GitHubAlertsSheetPreview() {
    FrigatePreview {
        AlertsSheetContent(
            state = GitHubState(connected = true, viewerLogin = "aglose", canDraft = true, hasDraftKey = true),
            onEnable = {},
            onEnableDrafts = {},
            onSaveDraftKey = {},
            onAllow = {},
            onDisconnect = {},
        )
    }
}

@Preview(name = "GitHub connection", widthDp = 412, heightDp = 915)
@Composable
private fun GitHubConnectPreview() {
    FrigatePreview { GitHubScreen(GitHubState(), PreviewActions) }
}

@Preview(name = "GitHub inbox", widthDp = 412, heightDp = 915)
@Composable
private fun GitHubInboxPreview() {
    val inbox = Inbox(
        viewer = Author("aglose"),
        repository = Repository(
            issues = Nodes(listOf(sampleIssue, sampleAnsweredIssue)),
            discussions = Nodes(listOf(sampleDiscussion)),
            pullRequests = Nodes(listOf(samplePr)),
        ),
        contributorDiscussions = Nodes(listOf(sampleContributorDiscussion)),
    )
    FrigatePreview {
        GitHubInboxView(
            state = GitHubState(connected = true, inbox = inbox, viewerLogin = "aglose", drafts = mapOf(sampleIssue.id to sampleDraft), canDraft = true),
            actions = PreviewActions,
            nowEpochSeconds = PREVIEW_NOW_EPOCH,
        )
    }
}

@Preview(name = "GitHub private access", widthDp = 412, heightDp = 915)
@Composable
private fun GitHubPrivateAccessPreview() {
    val inbox = Inbox(Author("aglose"), Repository(Nodes(listOf(sampleIssue)), Nodes()))
    FrigatePreview {
        GitHubInboxView(
            state = GitHubState(connected = true, inbox = inbox),
            actions = PreviewActions,
            nowEpochSeconds = PREVIEW_NOW_EPOCH,
        )
    }
}

@Preview(name = "GitHub thread", widthDp = 412, heightDp = 915)
@Composable
private fun GitHubThreadPreview() {
    FrigatePreview {
        GitHubThreadView(
            question = sampleAnsweredIssue,
            state = GitHubState(connected = true, thread = sampleAnsweredIssue, viewerLogin = "aglose"),
            actions = PreviewActions,
            nowEpochSeconds = PREVIEW_NOW_EPOCH,
        )
    }
}

@Preview(name = "GitHub discussion", widthDp = 412, heightDp = 915)
@Composable
private fun GitHubDiscussionPreview() {
    FrigatePreview {
        GitHubThreadView(
            question = sampleDiscussion,
            state = GitHubState(connected = true, thread = sampleDiscussion, viewerLogin = "aglose"),
            actions = PreviewActions,
            nowEpochSeconds = PREVIEW_NOW_EPOCH,
        )
    }
}

@Preview(name = "GitHub private discussion", widthDp = 412, heightDp = 915)
@Composable
private fun GitHubPrivateDiscussionPreview() {
    FrigatePreview {
        GitHubThreadView(
            question = sampleContributorDiscussion,
            state = GitHubState(connected = true, thread = sampleContributorDiscussion, viewerLogin = "aglose"),
            actions = PreviewActions,
            nowEpochSeconds = PREVIEW_NOW_EPOCH,
        )
    }
}

@Preview(name = "GitHub review", widthDp = 412, heightDp = 915)
@Composable
private fun GitHubReviewPreview() {
    FrigatePreview {
        GitHubThreadView(
            question = samplePr,
            state = GitHubState(connected = true, thread = samplePr, viewerLogin = "aglose", canDraft = true),
            actions = PreviewActions,
            nowEpochSeconds = PREVIEW_NOW_EPOCH,
            initialInlineTarget = sampleReviewThread.id,
        )
    }
}
