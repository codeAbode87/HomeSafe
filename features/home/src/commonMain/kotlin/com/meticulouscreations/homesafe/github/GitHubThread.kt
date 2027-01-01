package com.meticulouscreations.homesafe.github

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.OpenInNew
import androidx.compose.material.icons.filled.ArrowUpward
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.meticulouscreations.homesafe.text.resolve
import com.meticulouscreations.homesafe.ui.theme.LocalFrigateExtraColors
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.common_back
import homesafe.shared.generated.resources.github_badge_code_thread
import homesafe.shared.generated.resources.github_badge_op
import homesafe.shared.generated.resources.github_badge_opened
import homesafe.shared.generated.resources.github_badge_you
import homesafe.shared.generated.resources.github_clear_inline
import homesafe.shared.generated.resources.github_comment_count
import homesafe.shared.generated.resources.github_contributor_reply
import homesafe.shared.generated.resources.github_deleted
import homesafe.shared.generated.resources.github_draft_again
import homesafe.shared.generated.resources.github_draft_clear
import homesafe.shared.generated.resources.github_draft_edited
import homesafe.shared.generated.resources.github_draft_needs_key
import homesafe.shared.generated.resources.github_draft_none
import homesafe.shared.generated.resources.github_draft_use
import homesafe.shared.generated.resources.github_draft_waiting
import homesafe.shared.generated.resources.github_draft_write
import homesafe.shared.generated.resources.github_drafted
import homesafe.shared.generated.resources.github_drafting
import homesafe.shared.generated.resources.github_handle
import homesafe.shared.generated.resources.github_pending
import homesafe.shared.generated.resources.github_post
import homesafe.shared.generated.resources.github_reply_in_thread
import homesafe.shared.generated.resources.github_reply_inline_placeholder
import homesafe.shared.generated.resources.github_reply_placeholder
import homesafe.shared.generated.resources.github_reply_placeholder_generic
import homesafe.shared.generated.resources.github_replying_here
import homesafe.shared.generated.resources.github_replying_inline
import homesafe.shared.generated.resources.github_sent
import homesafe.shared.generated.resources.github_time_days
import homesafe.shared.generated.resources.github_time_hours
import homesafe.shared.generated.resources.github_time_minutes
import homesafe.shared.generated.resources.github_time_now
import homesafe.shared.generated.resources.github_view
import homesafe.shared.generated.resources.settings_refresh
import org.jetbrains.compose.resources.pluralStringResource
import org.jetbrains.compose.resources.stringResource
import kotlin.time.Clock
import kotlin.time.ExperimentalTime
import kotlin.time.Instant

private const val SECONDS_PER_MINUTE = 60L
private const val SECONDS_PER_HOUR = 3600L
private const val SECONDS_PER_DAY = 86_400L
private const val RELATIVE_MAX_DAYS = 7L
private const val MONOGRAM_CHARS = 2
private val ThreadMaxWidth = 680.dp
private val ReviewCardHeaderColor = Color(0xFF232528)
private const val COMPOSER_MAX_LINES = 9

private sealed interface TimelineItem {
    val sortKey: String
    val itemKey: String

    data class Comment(val post: Post) : TimelineItem {
        override val sortKey: String get() = post.submittedAt ?: post.createdAt
        override val itemKey: String get() = "c:${post.id}"
    }

    data class CodeThread(val thread: ReviewThread, val comments: List<Post>) : TimelineItem {
        override val sortKey: String
            get() = comments.firstOrNull()?.let { it.publishedAt ?: it.createdAt }.orEmpty()
        override val itemKey: String get() = "rt:${thread.id}"
    }
}

private fun Question.timelineItems(): List<TimelineItem> = buildList {
    comments.nodes.forEach { add(TimelineItem.Comment(it)) }
    reviews?.nodes?.filter { it.bodyText.isNotBlank() && it.state != "PENDING" }?.forEach {
        add(TimelineItem.Comment(it.copy(createdAt = it.submittedAt ?: it.createdAt)))
    }
    reviewThreads.nodes.forEach { thread ->
        val visible = thread.comments.nodes
            .filter { it.state != "PENDING" || it.reviewId != null }
            .map { it.copy(createdAt = it.publishedAt ?: it.createdAt, reviewId = thread.id) }
        if (visible.isNotEmpty()) add(TimelineItem.CodeThread(thread, visible))
    }
}.sortedBy { it.sortKey }

internal fun ReviewThread.locationLabel(): String = line?.let { "$path:$it" } ?: path

internal fun collapseSnippet(text: String): String =
    text.replace('`', ' ').replace('\n', ' ').replace('\r', ' ').replace(Regex("\\s+"), " ").trim()

@OptIn(ExperimentalTime::class)
@Composable
internal fun relativeTimeLabel(isoTimestamp: String, nowEpochSeconds: Long? = null): String {
    val parsed = remember(isoTimestamp) { runCatching { Instant.parse(isoTimestamp) }.getOrNull() }
    val nowSec = nowEpochSeconds ?: remember { Clock.System.now().epochSeconds }
    if (parsed == null) return isoTimestamp.substringBefore('T')
    val diffSec = (nowSec - parsed.epochSeconds).coerceAtLeast(0L)
    return when {
        diffSec < SECONDS_PER_MINUTE -> stringResource(Res.string.github_time_now)
        diffSec < SECONDS_PER_HOUR -> stringResource(Res.string.github_time_minutes, (diffSec / SECONDS_PER_MINUTE).toInt())
        diffSec < SECONDS_PER_DAY -> stringResource(Res.string.github_time_hours, (diffSec / SECONDS_PER_HOUR).toInt())
        diffSec < SECONDS_PER_DAY * RELATIVE_MAX_DAYS -> stringResource(Res.string.github_time_days, (diffSec / SECONDS_PER_DAY).toInt())
        else -> isoTimestamp.substringBefore('T')
    }
}

internal fun formatInlineCode(text: String, codeColor: Color, codeBackground: Color): AnnotatedString {
    if ('`' !in text) return AnnotatedString(text)
    val style = SpanStyle(
        fontFamily = FontFamily.Monospace,
        color = codeColor,
        background = codeBackground,
    )
    return buildAnnotatedString {
        var index = 0
        while (index < text.length) {
            val open = text.indexOf('`', index)
            val close = if (open >= 0) text.indexOf('`', open + 1) else -1
            if (open < 0 || close < 0) {
                append(text.substring(index))
                break
            }
            append(text.substring(index, open))
            val snippet = text.substring(open + 1, close)
            if (snippet.isNotEmpty() && '\n' !in snippet) {
                withStyle(style) { append(" $snippet ") }
            } else {
                append(text.substring(open, close + 1))
            }
            index = close + 1
        }
    }
}

@Composable
internal fun GitHubThreadView(
    question: Question,
    state: GitHubState,
    actions: GitHubActions,
    modifier: Modifier = Modifier,
    nowEpochSeconds: Long? = null,
    initialInlineTarget: String? = null,
) {
    val uri = LocalUriHandler.current
    val viewerLogin = state.resolvedViewerLogin
    val suggestion = remember(question, viewerLogin, state.drafts, state.draftsOn) {
        if (state.draftsOn) state.drafts.draftFor(question, viewerLogin) else null
    }
    var draft by rememberSaveable(question.id, state.sentId) { mutableStateOf(suggestion?.text.orEmpty()) }
    var targetReviewId by rememberSaveable(question.id, state.sentId) { mutableStateOf(initialInlineTarget ?: suggestion?.reviewId) }
    // The suggestion last put in the composer. One that comes later goes in only over that or an
    // empty box, and not away from a review thread the person picked: otherwise it waits for "Use it".
    var placed by rememberSaveable(question.id, state.sentId) { mutableStateOf(suggestion?.text) }
    var pickedTarget by rememberSaveable(question.id, state.sentId) { mutableStateOf(false) }
    fun place(reply: ReplyDraft) {
        draft = reply.text
        targetReviewId = reply.reviewId
        placed = reply.text
        pickedTarget = false
    }
    LaunchedEffect(suggestion) {
        val untouched = (draft.isBlank() || draft == placed) && !pickedTarget
        if (suggestion != null && suggestion.text != placed && untouched) place(suggestion)
    }
    val activeThread = remember(question.reviewThreads, targetReviewId) {
        targetReviewId?.let { id -> question.reviewThreads.nodes.find { it.id == id } }
    }
    val timeline = remember(question) { question.timelineItems() }

    Column(
        modifier = modifier
            .fillMaxSize()
            .background(MaterialTheme.colorScheme.background)
            .imePadding(),
    ) {
        ThreadTopBar(
            question = question,
            busy = state.busy,
            onBack = actions::close,
            onRefresh = actions::refresh,
            onOpenExternal = { uri.openUri(question.url) },
        )
        if (state.busy) {
            LinearProgressIndicator(
                modifier = Modifier.fillMaxWidth(),
                color = MaterialTheme.colorScheme.primary,
                trackColor = MaterialTheme.colorScheme.surfaceContainer,
            )
        }
        Box(modifier = Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.TopCenter) {
            LazyColumn(
                modifier = Modifier.fillMaxSize().widthIn(max = ThreadMaxWidth),
                contentPadding = PaddingValues(horizontal = 16.dp, vertical = 8.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                item(key = "op:${question.id}") {
                    OpeningPostSection(
                        question = question,
                        viewerLogin = viewerLogin,
                        nowEpochSeconds = nowEpochSeconds,
                    )
                }
                items(timeline, key = { it.itemKey }) { item ->
                    when (item) {
                        is TimelineItem.Comment -> CommentCard(
                            post = item.post,
                            opAuthor = question.author?.login,
                            viewerLogin = viewerLogin,
                            sentId = state.sentId,
                            nowEpochSeconds = nowEpochSeconds,
                        )

                        is TimelineItem.CodeThread -> ReviewThreadCard(
                            thread = item.thread,
                            comments = item.comments,
                            viewerLogin = viewerLogin,
                            sentId = state.sentId,
                            targeted = activeThread?.id == item.thread.id,
                            busy = state.busy,
                            nowEpochSeconds = nowEpochSeconds,
                            onTarget = {
                                targetReviewId = if (targetReviewId == item.thread.id) null else item.thread.id
                                pickedTarget = true
                            },
                        )
                    }
                }
                item(key = "bottom_spacer") { Spacer(Modifier.height(8.dp)) }
            }
        }
        DockedReplyComposer(
            contributors = question.contributors,
            draft = draft,
            onDraftChange = { draft = it },
            viewerLogin = viewerLogin,
            targetThread = activeThread,
            onClearTarget = {
                targetReviewId = null
                pickedTarget = true
            },
            busy = state.busy,
            error = state.error?.let { stringResource(it) },
            onSend = { actions.reply(draft, activeThread?.id) },
            suggestionBar = {
                if (!question.contributors && state.draftsOn && question.awaitingReply(viewerLogin) != null) {
                    SuggestionBar(
                        suggested = suggestion != null,
                        placed = when {
                            draft.isBlank() || placed == null || suggestion?.text != placed -> Placed.NO
                            draft == placed -> Placed.AS_WRITTEN
                            else -> Placed.EDITED
                        },
                        drafting = state.drafting,
                        canDraft = state.canDraft,
                        error = state.draftError?.resolve(),
                        enabled = !state.busy,
                        onUse = { suggestion?.let(::place) },
                        onClear = {
                            draft = ""
                            if (!pickedTarget) targetReviewId = null
                        },
                        onRedraft = actions::redraft,
                    )
                }
            },
        )
    }
}

@Composable
private fun ThreadTopBar(
    question: Question,
    busy: Boolean,
    onBack: () -> Unit,
    onRefresh: () -> Unit,
    onOpenExternal: () -> Unit,
) {
    val accent = kindAccentColor(question.kind)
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
                Icons.AutoMirrored.Filled.ArrowBack,
                contentDescription = stringResource(Res.string.common_back),
                tint = MaterialTheme.colorScheme.primary,
            )
        }
        Box(modifier = Modifier.weight(1f), contentAlignment = Alignment.Center) {
            Surface(
                shape = CircleShape,
                color = MaterialTheme.colorScheme.surface,
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.4f)),
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Icon(
                        imageVector = kindIcon(question.kind),
                        contentDescription = null,
                        tint = accent,
                        modifier = Modifier.size(15.dp),
                    )
                    Text(
                        text = questionLabel(question),
                        style = MaterialTheme.typography.labelMedium,
                        color = MaterialTheme.colorScheme.onSurface,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
        }
        TonalCircleIconButton(
            onClick = onRefresh,
            enabled = !busy,
            contentDescription = stringResource(Res.string.settings_refresh),
            icon = Icons.Filled.Refresh,
        )
        TonalCircleIconButton(
            onClick = onOpenExternal,
            enabled = true,
            contentDescription = stringResource(Res.string.github_view),
            icon = Icons.AutoMirrored.Filled.OpenInNew,
        )
    }
}

@Composable
private fun OpeningPostSection(
    question: Question,
    viewerLogin: String?,
    nowEpochSeconds: Long?,
) {
    val extra = LocalFrigateExtraColors.current
    val authorLogin = question.author?.login
    val isMe = viewerLogin != null && authorLogin == viewerLogin
    Column(
        modifier = Modifier.fillMaxWidth().padding(horizontal = 2.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Text(
            text = question.title,
            style = MaterialTheme.typography.headlineSmall,
            color = extra.textPrimary,
        )
        AuthorHeaderRow(
            authorLogin = authorLogin,
            isMe = isMe,
            roleBadge = stringResource(if (isMe) Res.string.github_badge_you else Res.string.github_badge_opened),
            timestamp = relativeTimeLabel(question.createdAt, nowEpochSeconds),
        )
        if (question.bodyText.isNotBlank()) {
            RichPostBody(question.bodyText)
        }
        Spacer(Modifier.height(4.dp))
        HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.35f))
    }
}

@Composable
private fun CommentCard(
    post: Post,
    opAuthor: String?,
    viewerLogin: String?,
    sentId: String?,
    nowEpochSeconds: Long?,
) {
    val authorLogin = post.author?.login
    val isMe = viewerLogin != null && authorLogin == viewerLogin
    val isOp = opAuthor != null && authorLogin == opAuthor && !isMe
    val containerColor = if (isMe) {
        MaterialTheme.colorScheme.primary.copy(alpha = 0.09f)
    } else {
        MaterialTheme.colorScheme.surface
    }
    val borderColor = if (isMe) {
        MaterialTheme.colorScheme.primary.copy(alpha = 0.32f)
    } else {
        MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.35f)
    }
    val badge = when {
        isMe -> stringResource(Res.string.github_badge_you)
        isOp -> stringResource(Res.string.github_badge_op)
        else -> null
    }

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        color = containerColor,
        border = BorderStroke(1.dp, borderColor),
    ) {
        Column(
            modifier = Modifier.padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            AuthorHeaderRow(
                authorLogin = authorLogin,
                isMe = isMe,
                roleBadge = badge,
                timestamp = relativeTimeLabel(post.createdAt, nowEpochSeconds),
            )
            if (post.bodyText.isNotBlank()) {
                RichPostBody(post.bodyText)
            }
            if (post.id == sentId) {
                PostedNoticeRow(pending = post.state == "PENDING")
            }
            if (post.replies.nodes.isNotEmpty()) {
                NestedRepliesBlock(
                    replies = post.replies.nodes,
                    opAuthor = opAuthor,
                    viewerLogin = viewerLogin,
                    sentId = sentId,
                    nowEpochSeconds = nowEpochSeconds,
                )
            }
        }
    }
}

@Composable
private fun NestedRepliesBlock(
    replies: List<Post>,
    opAuthor: String?,
    viewerLogin: String?,
    sentId: String?,
    nowEpochSeconds: Long?,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .height(IntrinsicSize.Min)
            .padding(top = 4.dp, start = 6.dp),
    ) {
        Box(
            modifier = Modifier
                .width(2.dp)
                .fillMaxHeight()
                .clip(CircleShape)
                .background(MaterialTheme.colorScheme.outline.copy(alpha = 0.45f)),
        )
        Spacer(Modifier.width(12.dp))
        Column(
            modifier = Modifier.weight(1f),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            replies.forEach { reply ->
                val authorLogin = reply.author?.login
                val isMe = viewerLogin != null && authorLogin == viewerLogin
                val isOp = opAuthor != null && authorLogin == opAuthor && !isMe
                val badge = when {
                    isMe -> stringResource(Res.string.github_badge_you)
                    isOp -> stringResource(Res.string.github_badge_op)
                    else -> null
                }
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    AuthorHeaderRow(
                        authorLogin = authorLogin,
                        isMe = isMe,
                        roleBadge = badge,
                        timestamp = relativeTimeLabel(reply.createdAt, nowEpochSeconds),
                        compact = true,
                    )
                    if (reply.bodyText.isNotBlank()) {
                        RichPostBody(reply.bodyText)
                    }
                    if (reply.id == sentId) {
                        PostedNoticeRow(pending = reply.state == "PENDING")
                    }
                }
            }
        }
    }
}

@Composable
private fun ReviewThreadCard(
    thread: ReviewThread,
    comments: List<Post>,
    viewerLogin: String?,
    sentId: String?,
    targeted: Boolean,
    busy: Boolean,
    nowEpochSeconds: Long?,
    onTarget: () -> Unit,
) {
    val extra = LocalFrigateExtraColors.current
    val blue = extra.vehiclesMarker
    val borderColor = if (targeted) MaterialTheme.colorScheme.primary else blue.copy(alpha = 0.34f)
    val borderWidth = if (targeted) 1.5.dp else 1.dp

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(18.dp),
        color = MaterialTheme.colorScheme.surface,
        border = BorderStroke(borderWidth, borderColor),
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .background(ReviewCardHeaderColor)
                    .padding(horizontal = 13.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Icon(
                    imageVector = GitHubFileIcon,
                    contentDescription = null,
                    tint = blue,
                    modifier = Modifier.size(15.dp),
                )
                Text(
                    text = thread.locationLabel(),
                    style = MaterialTheme.typography.labelMedium.copy(fontFamily = FontFamily.Monospace),
                    color = blue,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                InlinePill(
                    text = stringResource(Res.string.github_badge_code_thread),
                    containerColor = blue.copy(alpha = 0.16f),
                    contentColor = blue,
                )
            }
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.3f))
            Column(
                modifier = Modifier.padding(14.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                comments.forEachIndexed { index, comment ->
                    if (index > 0) {
                        HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.25f))
                    }
                    val authorLogin = comment.author?.login
                    val isMe = viewerLogin != null && authorLogin == viewerLogin
                    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        AuthorHeaderRow(
                            authorLogin = authorLogin,
                            isMe = isMe,
                            roleBadge = if (isMe) stringResource(Res.string.github_badge_you) else null,
                            timestamp = relativeTimeLabel(comment.createdAt, nowEpochSeconds),
                        )
                        if (comment.bodyText.isNotBlank()) {
                            RichPostBody(comment.bodyText)
                        }
                        if (comment.id == sentId) {
                            PostedNoticeRow(pending = comment.state == "PENDING")
                        }
                    }
                }
                Row(
                    modifier = Modifier.fillMaxWidth().padding(top = 2.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    val pillColor = if (targeted) MaterialTheme.colorScheme.primary else blue
                    Surface(
                        onClick = onTarget,
                        enabled = !busy,
                        shape = CircleShape,
                        color = pillColor.copy(alpha = 0.16f),
                        border = BorderStroke(1.dp, pillColor.copy(alpha = 0.45f)),
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 12.dp, vertical = 7.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            Icon(
                                imageVector = GitHubReplyIcon,
                                contentDescription = null,
                                tint = pillColor,
                                modifier = Modifier.size(14.dp),
                            )
                            Text(
                                text = stringResource(
                                    if (targeted) Res.string.github_replying_here else Res.string.github_reply_in_thread,
                                ),
                                style = MaterialTheme.typography.labelMedium,
                                color = pillColor,
                            )
                        }
                    }
                    Text(
                        text = pluralStringResource(Res.plurals.github_comment_count, comments.size, comments.size),
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.8f),
                    )
                }
            }
        }
    }
}

/** Whether what is in the composer is the current suggestion. */
private enum class Placed { NO, AS_WRITTEN, EDITED }

/** Over the composer: where Claude's draft stands, and what to do with it. */
@Composable
private fun SuggestionBar(
    suggested: Boolean,
    placed: Placed,
    drafting: Boolean,
    canDraft: Boolean,
    error: String?,
    enabled: Boolean,
    onUse: () -> Unit,
    onClear: () -> Unit,
    onRedraft: () -> Unit,
) {
    val label = when {
        drafting -> stringResource(Res.string.github_drafting)
        error != null -> error
        placed == Placed.AS_WRITTEN -> stringResource(Res.string.github_drafted)
        placed == Placed.EDITED -> stringResource(Res.string.github_draft_edited)
        suggested -> stringResource(Res.string.github_draft_waiting)
        canDraft -> stringResource(Res.string.github_draft_none)
        else -> stringResource(Res.string.github_draft_needs_key)
    }
    Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        if (drafting) {
            CircularProgressIndicator(modifier = Modifier.size(14.dp), strokeWidth = 2.dp)
        } else {
            Icon(
                imageVector = Icons.Outlined.AutoAwesome,
                contentDescription = null,
                tint = MaterialTheme.colorScheme.primary,
                modifier = Modifier.size(15.dp),
            )
        }
        Text(
            text = label,
            style = MaterialTheme.typography.labelMedium,
            color = if (error != null && !drafting) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.weight(1f).padding(vertical = 6.dp),
        )
        if (!drafting) {
            if (placed == Placed.AS_WRITTEN) {
                SuggestionAction(stringResource(Res.string.github_draft_clear), enabled, onClear)
            } else if (suggested && placed == Placed.NO) {
                SuggestionAction(stringResource(Res.string.github_draft_use), enabled, onUse)
            }
            if (canDraft) {
                SuggestionAction(stringResource(if (suggested) Res.string.github_draft_again else Res.string.github_draft_write), enabled, onRedraft)
            }
        }
    }
}

@Composable
private fun SuggestionAction(label: String, enabled: Boolean, onClick: () -> Unit) {
    TextButton(onClick = onClick, enabled = enabled, contentPadding = PaddingValues(horizontal = 8.dp)) {
        Text(text = label, style = MaterialTheme.typography.labelMedium)
    }
}

@Composable
private fun DockedReplyComposer(
    contributors: Boolean,
    draft: String,
    onDraftChange: (String) -> Unit,
    viewerLogin: String?,
    targetThread: ReviewThread?,
    onClearTarget: () -> Unit,
    busy: Boolean,
    error: String?,
    onSend: () -> Unit,
    suggestionBar: @Composable () -> Unit,
) {
    val extra = LocalFrigateExtraColors.current
    val blue = extra.vehiclesMarker
    val placeholder = when {
        contributors -> stringResource(Res.string.github_contributor_reply)
        targetThread != null -> stringResource(Res.string.github_reply_inline_placeholder, targetThread.locationLabel())
        viewerLogin != null -> stringResource(Res.string.github_reply_placeholder, viewerLogin)
        else -> stringResource(Res.string.github_reply_placeholder_generic)
    }

    Surface(
        modifier = Modifier.fillMaxWidth(),
        color = MaterialTheme.colorScheme.surfaceContainer,
        tonalElevation = 2.dp,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .border(0.5.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.35f))
                .navigationBarsPadding()
                .padding(horizontal = 14.dp, vertical = 10.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            if (error != null) {
                Text(
                    text = error,
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.error,
                )
            }
            suggestionBar()
            AnimatedVisibility(visible = targetThread != null) {
                targetThread?.let { thread ->
                    Surface(
                        shape = RoundedCornerShape(12.dp),
                        color = blue.copy(alpha = 0.14f),
                        border = BorderStroke(1.dp, blue.copy(alpha = 0.32f)),
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth().padding(start = 10.dp, end = 4.dp, top = 4.dp, bottom = 4.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Icon(
                                imageVector = GitHubReplyIcon,
                                contentDescription = null,
                                tint = blue,
                                modifier = Modifier.size(14.dp),
                            )
                            Text(
                                text = stringResource(Res.string.github_replying_inline, thread.locationLabel()),
                                style = MaterialTheme.typography.labelMedium,
                                color = blue,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                modifier = Modifier.weight(1f),
                            )
                            IconButton(
                                onClick = onClearTarget,
                                enabled = !busy,
                                modifier = Modifier.size(28.dp),
                            ) {
                                Icon(
                                    imageVector = Icons.Filled.Close,
                                    contentDescription = stringResource(Res.string.github_clear_inline),
                                    tint = MaterialTheme.colorScheme.onSurfaceVariant,
                                    modifier = Modifier.size(16.dp),
                                )
                            }
                        }
                    }
                }
            }
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.Bottom,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .clip(RoundedCornerShape(22.dp))
                        .background(MaterialTheme.colorScheme.background)
                        .border(
                            width = 1.dp,
                            color = MaterialTheme.colorScheme.outline.copy(alpha = 0.4f),
                            shape = RoundedCornerShape(22.dp),
                        )
                        .padding(horizontal = 14.dp, vertical = 11.dp),
                ) {
                    if (draft.isEmpty()) {
                        Text(
                            text = placeholder,
                            style = MaterialTheme.typography.bodyMedium.copy(fontSize = 14.sp, lineHeight = 20.sp),
                            color = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.65f),
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                    BasicTextField(
                        value = draft,
                        onValueChange = onDraftChange,
                        enabled = !busy,
                        maxLines = COMPOSER_MAX_LINES,
                        textStyle = MaterialTheme.typography.bodyMedium.copy(
                            fontSize = 14.sp,
                            lineHeight = 20.sp,
                            color = extra.textPrimary,
                        ),
                        cursorBrush = SolidColor(MaterialTheme.colorScheme.primary),
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
                val canSend = !busy && draft.isNotBlank()
                Surface(
                    onClick = onSend,
                    enabled = canSend,
                    shape = CircleShape,
                    color = if (canSend) {
                        MaterialTheme.colorScheme.primary
                    } else {
                        MaterialTheme.colorScheme.primary.copy(alpha = 0.28f)
                    },
                    modifier = Modifier.size(42.dp),
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Icon(
                            imageVector = Icons.Filled.ArrowUpward,
                            contentDescription = stringResource(Res.string.github_post),
                            tint = MaterialTheme.colorScheme.onPrimary,
                            modifier = Modifier.size(20.dp),
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun AuthorHeaderRow(
    authorLogin: String?,
    isMe: Boolean,
    roleBadge: String?,
    timestamp: String,
    compact: Boolean = false,
) {
    val displayName = authorLogin?.let { stringResource(Res.string.github_handle, it) }
        ?: stringResource(Res.string.github_deleted)
    val monogram = remember(authorLogin) {
        (authorLogin ?: "?").take(MONOGRAM_CHARS).uppercase()
    }
    val avatarSize = if (compact) 20.dp else 24.dp
    Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Box(
            modifier = Modifier
                .size(avatarSize)
                .clip(CircleShape)
                .background(
                    if (isMe) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.surfaceContainerHigh,
                ),
            contentAlignment = Alignment.Center,
        ) {
            Text(
                text = monogram,
                style = MaterialTheme.typography.labelSmall.copy(
                    fontSize = if (compact) 9.sp else 10.sp,
                    fontWeight = FontWeight.Bold,
                ),
                color = if (isMe) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        Text(
            text = displayName,
            style = if (compact) MaterialTheme.typography.labelMedium else MaterialTheme.typography.labelLarge,
            color = LocalFrigateExtraColors.current.textPrimary,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        if (roleBadge != null) {
            InlinePill(
                text = roleBadge,
                containerColor = if (isMe) {
                    MaterialTheme.colorScheme.primary.copy(alpha = 0.2f)
                } else {
                    MaterialTheme.colorScheme.surfaceContainerHigh
                },
                contentColor = if (isMe) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        Spacer(Modifier.weight(1f))
        Text(
            text = timestamp,
            style = MaterialTheme.typography.labelSmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.78f),
        )
    }
}

@Composable
private fun RichPostBody(text: String) {
    val codeColor = MaterialTheme.colorScheme.primary
    val codeBg = MaterialTheme.colorScheme.surfaceContainerHigh
    val formatted = remember(text, codeColor, codeBg) { formatInlineCode(text, codeColor, codeBg) }
    Text(
        text = formatted,
        style = MaterialTheme.typography.bodyMedium.copy(fontSize = 14.5.sp, lineHeight = 22.sp),
        color = MaterialTheme.colorScheme.onSurface,
    )
}

@Composable
private fun PostedNoticeRow(pending: Boolean) {
    Row(
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(5.dp),
    ) {
        Icon(
            imageVector = Icons.Filled.Check,
            contentDescription = null,
            tint = MaterialTheme.colorScheme.secondary,
            modifier = Modifier.size(14.dp),
        )
        Text(
            text = stringResource(if (pending) Res.string.github_pending else Res.string.github_sent),
            style = MaterialTheme.typography.labelSmall,
            color = MaterialTheme.colorScheme.secondary,
        )
    }
}
