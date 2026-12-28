package com.meticulouscreations.homesafe.github

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.path
import androidx.compose.ui.unit.dp

internal val GitHubIssueIcon: ImageVector by lazy {
    ImageVector.Builder(
        name = "GitHubIssue",
        defaultWidth = 24.dp,
        defaultHeight = 24.dp,
        viewportWidth = 24f,
        viewportHeight = 24f,
    ).apply {
        path(
            stroke = SolidColor(Color.Black),
            strokeLineWidth = 2f,
            strokeLineCap = StrokeCap.Round,
            strokeLineJoin = StrokeJoin.Round,
        ) {
            moveTo(21f, 12f)
            arcTo(9f, 9f, 0f, isMoreThanHalf = true, isPositiveArc = true, 3f, 12f)
            arcTo(9f, 9f, 0f, isMoreThanHalf = true, isPositiveArc = true, 21f, 12f)
            close()
        }
        path(fill = SolidColor(Color.Black)) {
            moveTo(14.2f, 12f)
            arcTo(2.2f, 2.2f, 0f, isMoreThanHalf = true, isPositiveArc = true, 9.8f, 12f)
            arcTo(2.2f, 2.2f, 0f, isMoreThanHalf = true, isPositiveArc = true, 14.2f, 12f)
            close()
        }
    }.build()
}

/** The purple of the GitHub questions tile in the app launcher and of its notifications. */
internal val GitHubAccent = Color(0xFF8250DF)

internal val GitHubDiscussionIcon: ImageVector by lazy {
    ImageVector.Builder(
        name = "GitHubDiscussion",
        defaultWidth = 24.dp,
        defaultHeight = 24.dp,
        viewportWidth = 24f,
        viewportHeight = 24f,
    ).apply {
        path(
            stroke = SolidColor(Color.Black),
            strokeLineWidth = 2f,
            strokeLineCap = StrokeCap.Round,
            strokeLineJoin = StrokeJoin.Round,
        ) {
            moveTo(21f, 15f)
            arcTo(2f, 2f, 0f, isMoreThanHalf = false, isPositiveArc = true, 19f, 17f)
            horizontalLineTo(7f)
            lineTo(3f, 21f)
            verticalLineTo(5f)
            arcTo(2f, 2f, 0f, isMoreThanHalf = false, isPositiveArc = true, 5f, 3f)
            horizontalLineTo(19f)
            arcTo(2f, 2f, 0f, isMoreThanHalf = false, isPositiveArc = true, 21f, 5f)
            close()
        }
        path(
            stroke = SolidColor(Color.Black),
            strokeLineWidth = 1.9f,
            strokeLineCap = StrokeCap.Round,
            strokeLineJoin = StrokeJoin.Round,
        ) {
            moveTo(9.6f, 8.6f)
            curveTo(9.9f, 7.4f, 10.9f, 6.7f, 12.1f, 6.7f)
            curveTo(13.5f, 6.7f, 14.5f, 7.5f, 14.5f, 8.7f)
            curveTo(14.5f, 9.9f, 13.4f, 10.4f, 12.6f, 10.9f)
            curveTo(12.2f, 11.2f, 12f, 11.5f, 12f, 12f)
        }
        path(fill = SolidColor(Color.Black)) {
            moveTo(13.1f, 14.6f)
            arcTo(1.1f, 1.1f, 0f, isMoreThanHalf = true, isPositiveArc = true, 10.9f, 14.6f)
            arcTo(1.1f, 1.1f, 0f, isMoreThanHalf = true, isPositiveArc = true, 13.1f, 14.6f)
            close()
        }
    }.build()
}

internal val GitHubPullRequestIcon: ImageVector by lazy {
    ImageVector.Builder(
        name = "GitHubPullRequest",
        defaultWidth = 24.dp,
        defaultHeight = 24.dp,
        viewportWidth = 24f,
        viewportHeight = 24f,
    ).apply {
        path(
            stroke = SolidColor(Color.Black),
            strokeLineWidth = 2f,
            strokeLineCap = StrokeCap.Round,
            strokeLineJoin = StrokeJoin.Round,
        ) {
            moveTo(9f, 6f)
            arcTo(3f, 3f, 0f, isMoreThanHalf = true, isPositiveArc = true, 3f, 6f)
            arcTo(3f, 3f, 0f, isMoreThanHalf = true, isPositiveArc = true, 9f, 6f)
            moveTo(21f, 18f)
            arcTo(3f, 3f, 0f, isMoreThanHalf = true, isPositiveArc = true, 15f, 18f)
            arcTo(3f, 3f, 0f, isMoreThanHalf = true, isPositiveArc = true, 21f, 18f)
            moveTo(6f, 9f)
            verticalLineTo(21f)
            moveTo(13f, 6f)
            horizontalLineTo(16f)
            arcTo(2f, 2f, 0f, isMoreThanHalf = false, isPositiveArc = true, 18f, 8f)
            verticalLineTo(15f)
        }
    }.build()
}

internal val GitHubCommentIcon: ImageVector by lazy {
    ImageVector.Builder(
        name = "GitHubComment",
        defaultWidth = 24.dp,
        defaultHeight = 24.dp,
        viewportWidth = 24f,
        viewportHeight = 24f,
    ).apply {
        path(
            stroke = SolidColor(Color.Black),
            strokeLineWidth = 2f,
            strokeLineCap = StrokeCap.Round,
            strokeLineJoin = StrokeJoin.Round,
        ) {
            moveTo(21f, 15f)
            arcTo(2f, 2f, 0f, isMoreThanHalf = false, isPositiveArc = true, 19f, 17f)
            horizontalLineTo(7f)
            lineTo(3f, 21f)
            verticalLineTo(5f)
            arcTo(2f, 2f, 0f, isMoreThanHalf = false, isPositiveArc = true, 5f, 3f)
            horizontalLineTo(19f)
            arcTo(2f, 2f, 0f, isMoreThanHalf = false, isPositiveArc = true, 21f, 5f)
            close()
        }
    }.build()
}

internal val GitHubFileIcon: ImageVector by lazy {
    ImageVector.Builder(
        name = "GitHubFile",
        defaultWidth = 24.dp,
        defaultHeight = 24.dp,
        viewportWidth = 24f,
        viewportHeight = 24f,
    ).apply {
        path(
            stroke = SolidColor(Color.Black),
            strokeLineWidth = 2f,
            strokeLineCap = StrokeCap.Round,
            strokeLineJoin = StrokeJoin.Round,
        ) {
            moveTo(14.5f, 2f)
            horizontalLineTo(6f)
            arcTo(2f, 2f, 0f, isMoreThanHalf = false, isPositiveArc = false, 4f, 4f)
            verticalLineTo(20f)
            arcTo(2f, 2f, 0f, isMoreThanHalf = false, isPositiveArc = false, 6f, 22f)
            horizontalLineTo(18f)
            arcTo(2f, 2f, 0f, isMoreThanHalf = false, isPositiveArc = false, 20f, 20f)
            verticalLineTo(7.5f)
            close()
            moveTo(14f, 2f)
            verticalLineTo(8f)
            horizontalLineTo(20f)
        }
    }.build()
}

internal val GitHubReplyIcon: ImageVector by lazy {
    ImageVector.Builder(
        name = "GitHubReply",
        defaultWidth = 24.dp,
        defaultHeight = 24.dp,
        viewportWidth = 24f,
        viewportHeight = 24f,
    ).apply {
        path(
            stroke = SolidColor(Color.Black),
            strokeLineWidth = 2f,
            strokeLineCap = StrokeCap.Round,
            strokeLineJoin = StrokeJoin.Round,
        ) {
            moveTo(9f, 17f)
            lineTo(4f, 12f)
            lineTo(9f, 7f)
            moveTo(20f, 18f)
            verticalLineTo(16f)
            arcTo(4f, 4f, 0f, isMoreThanHalf = false, isPositiveArc = false, 16f, 12f)
            horizontalLineTo(4f)
        }
    }.build()
}
