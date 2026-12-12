// Public on purpose, as the other preview files are (see HomePreviews.kt).
@file:Suppress("ktlint:compose:preview-public-check")

package com.meticulouscreations.homesafe.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import com.meticulouscreations.homesafe.domain.model.CameraLinks
import com.meticulouscreations.homesafe.domain.model.MomentEvent
import com.meticulouscreations.homesafe.domain.model.groupIntoVisits
import com.meticulouscreations.homesafe.ui.preview.previewNowEpochSeconds
import com.meticulouscreations.homesafe.ui.theme.FrigateTheme
import com.meticulouscreations.homesafe.viewmodel.toItem
import kotlinx.datetime.TimeZone
import kotlinx.datetime.toLocalDateTime
import kotlin.time.ExperimentalTime
import kotlin.time.Instant

/*
 * Someone crossing the Front Yard to the Front Door, as one card: closed, and opened onto its two
 * clips, each naming its camera. Folded by the feed's own rule ([groupIntoVisits] with the two
 * cameras linked) and presented as the feed does, so the words are the real ones. Then the chips
 * on the camera page that switch to the visit's other camera.
 */

@Preview(name = "Cross-camera visit card", widthDp = CROSS_CAMERA_PREVIEW_WIDTH_DP)
@Composable
fun CrossCameraVisitCardPreview() {
    CrossCameraSample(clipsOpen = false)
}

@Preview(name = "Cross-camera visit card, opened", widthDp = CROSS_CAMERA_PREVIEW_WIDTH_DP)
@Composable
fun CrossCameraVisitCardOpenPreview() {
    CrossCameraSample(clipsOpen = true)
}

@Preview(name = "Camera page, also seen on", widthDp = CROSS_CAMERA_PREVIEW_WIDTH_DP)
@Composable
fun AlsoSeenOnPreview() {
    FrigateTheme {
        Column(modifier = Modifier.width(CROSS_CAMERA_PREVIEW_WIDTH_DP.dp).background(MaterialTheme.colorScheme.background).padding(16.dp)) {
            AlsoSeenOn(cameraName = "amcrest_1", visitCameras = listOf("hikvision_1", "amcrest_1", "hikvision_2"), onSwitch = {})
        }
    }
}

@OptIn(ExperimentalTime::class)
@Composable
private fun CrossCameraSample(clipsOpen: Boolean) {
    val start = previewNowEpochSeconds - 600
    val events = listOf(
        MomentEvent("yard", "hikvision_1", "person", null, start, start + 24, 0.9, hasClip = true, hasSnapshot = false, zones = listOf("front_lawn")),
        MomentEvent("door", "amcrest_1", "person", null, start + 40, start + 95, 0.92, hasClip = true, hasSnapshot = false, zones = listOf("porch")),
    )
    val visit = events.groupIntoVisits(CameraLinks(listOf(listOf("hikvision_1", "amcrest_1")))).single()
    val day = Instant.fromEpochSeconds(previewNowEpochSeconds.toLong()).toLocalDateTime(TimeZone.currentSystemDefault()).date
    FrigateTheme {
        Column(
            modifier = Modifier.width(CROSS_CAMERA_PREVIEW_WIDTH_DP.dp).background(MaterialTheme.colorScheme.background).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            MomentEntryPreview(item = visit.toItem(day, thumbnailUrl = null), clipsOpen = clipsOpen)
        }
    }
}

private const val CROSS_CAMERA_PREVIEW_WIDTH_DP = 400
