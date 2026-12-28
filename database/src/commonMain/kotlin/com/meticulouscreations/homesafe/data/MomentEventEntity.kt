package com.meticulouscreations.homesafe.data

import androidx.room3.ColumnInfo
import androidx.room3.Entity
import androidx.room3.Index

/**
 * One detection, kept on the device so the Moments feed has something to show the instant it
 * opens — before the first poll answers, and at all if the server can't be reached.
 *
 * Rows are filed under the server's identity (`ActiveConnection.serverUrl`), not the address
 * in use, so a LAN ↔ Tailscale route flip reads the same cache rather than an empty one.
 *
 * What's stored is a detection already *placed* — run through `inZones`, so it carries the zones
 * it was actually in and the ones the zones rejected were never written — but not yet folded: a
 * parked car's sightings are separate rows, and `MomentEvent.sightings` is always 1 on the way
 * out. Folding is what the feed makes of the rows it has, and it has to be redone as pages join.
 */
@Entity(
    primaryKeys = ["serverUrl", "id"],
    // The feed's only question is "this server's newest, before X", so that is the index.
    indices = [Index(value = ["serverUrl", "startEpochSeconds"])],
)
data class MomentEventEntity(
    val serverUrl: String,
    val id: String,
    val cameraName: String,
    val label: String,
    val subLabel: String?,
    val startEpochSeconds: Double,
    val endEpochSeconds: Double?,
    val topScore: Double?,
    val hasClip: Boolean,
    val hasSnapshot: Boolean,
    /** `MomentEvent.zones`, newline-separated — a Frigate zone name can't contain one. */
    val zones: String,
    /** `MomentEvent.pathPoints` as "x,y" pairs separated by ";". */
    val pathPoints: String,
    val boxX: Double?,
    val boxY: Double?,
    val boxW: Double?,
    val boxH: Double?,
    val subLabelScore: Double?,
    /**
     * `MomentEvent.pathEpochSeconds`, one per point of [pathPoints], separated by ";". Empty on a
     * row written before the column existed: such a path is judged by its shape alone until the
     * next fetch rewrites the row.
     */
    @ColumnInfo(defaultValue = "") val pathEpochSeconds: String = "",
)
