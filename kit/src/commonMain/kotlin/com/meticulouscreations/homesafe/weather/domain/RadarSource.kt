package com.meticulouscreations.homesafe.weather.domain

import androidx.compose.runtime.Immutable

/** Where a radar loop's pictures come from, which decides how far they can be zoomed and who is credited. */
enum class RadarSource {
    /** NOAA's MRMS mosaic of the US radars, and the HRRR model's forecast of it, served as tiles by the Iowa Environmental Mesonet. */
    US_MRMS,

    /** RainViewer's worldwide composite: the past two hours, coarser, and no forecast. */
    RAINVIEWER,
}

/**
 * One picture of a radar loop: what the radars saw at [epochSeconds], or with [forecast] what a
 * model expects them to see then. [tileUrl] is a web-mercator tile address with `{z}`, `{x}`
 * and `{y}` to fill in; tiles exist up to [maxZoom] and are stretched beyond it.
 */
@Immutable
data class RadarFrame(val epochSeconds: Long, val forecast: Boolean, val tileUrl: String, val maxZoom: Int) {
    fun url(z: Int, x: Int, y: Int): String = tileUrl.replace("{z}", z.toString()).replace("{x}", x.toString()).replace("{y}", y.toString())
}

/** A radar loop, oldest frame first; [latestObserved] is the index of the newest one that was actually seen. */
@Immutable
data class RadarTimeline(val source: RadarSource, val frames: List<RadarFrame>) {
    val latestObserved: Int get() = frames.indexOfLast { !it.forecast }.coerceAtLeast(0)
}
