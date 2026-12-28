package com.meticulouscreations.homesafe.data

import com.meticulouscreations.homesafe.domain.model.DetectionBox
import com.meticulouscreations.homesafe.domain.model.MaskPoint
import com.meticulouscreations.homesafe.domain.model.MomentEvent

internal fun MomentEvent.toEntity(serverUrl: String): MomentEventEntity = MomentEventEntity(
    serverUrl = serverUrl,
    id = id,
    cameraName = cameraName,
    label = label,
    subLabel = subLabel,
    startEpochSeconds = startEpochSeconds,
    endEpochSeconds = endEpochSeconds,
    topScore = topScore,
    hasClip = hasClip,
    hasSnapshot = hasSnapshot,
    zones = zones.joinToString(ZONE_SEPARATOR),
    pathPoints = pathPoints.joinToString(POINT_SEPARATOR) { "${it.x},${it.y}" },
    boxX = box?.x,
    boxY = box?.y,
    boxW = box?.w,
    boxH = box?.h,
    subLabelScore = subLabelScore,
    pathEpochSeconds = pathEpochSeconds.joinToString(POINT_SEPARATOR),
)

internal fun MomentEventEntity.toDomain(): MomentEvent = MomentEvent(
    id = id,
    cameraName = cameraName,
    label = label,
    subLabel = subLabel,
    startEpochSeconds = startEpochSeconds,
    endEpochSeconds = endEpochSeconds,
    topScore = topScore,
    hasClip = hasClip,
    hasSnapshot = hasSnapshot,
    zones = zones.split(ZONE_SEPARATOR).filter { it.isNotEmpty() },
    pathPoints = pathPoints.split(POINT_SEPARATOR).mapNotNull { it.toMaskPointOrNull() },
    box = DetectionBox.fromFractions(listOfNotNull(boxX, boxY, boxW, boxH)),
    subLabelScore = subLabelScore,
    pathEpochSeconds = pathEpochSeconds.split(POINT_SEPARATOR).mapNotNull { it.toDoubleOrNull() },
)

private const val ZONE_SEPARATOR = "\n"
private const val POINT_SEPARATOR = ";"

/** A row written by an older build, or a half-written one, is skipped rather than read as (0, 0). */
private fun String.toMaskPointOrNull(): MaskPoint? {
    val x = substringBefore(',').toDoubleOrNull() ?: return null
    val y = substringAfter(',', missingDelimiterValue = "").toDoubleOrNull() ?: return null
    return MaskPoint(x, y)
}
