package com.meticulouscreations.homesafe.fitness.domain

import kotlin.math.abs
import kotlin.math.roundToLong

private const val HEART_TOLERANCE_SECONDS = 30L
internal const val TRACK_TOLERANCE_SECONDS = 45L

/** Keep the same wall clock for all tracks. Gaps in GPS or sensor coverage stay gaps. */
class RunTimeline(private val run: Run, detail: RunDetail) {
    val duration = (run.endEpochSeconds - run.startEpochSeconds).coerceAtLeast(1)
    private val route = detail.route.filter { it.epochSeconds != null }.sortedBy { it.epochSeconds }
    val elevation = route.mapNotNull { point ->
        point.altitudeMeters?.takeIf { it.isFinite() }?.let { HealthSample(requireNotNull(point.epochSeconds), it) }
    }
    val pace = detail.distance.mapNotNull { span ->
        val seconds = span.endEpochSeconds - span.startEpochSeconds
        if (seconds <= 0 || span.meters <= 0) return@mapNotNull null
        val secondsPerMile = seconds * METERS_PER_MILE / span.meters
        if (secondsPerMile !in 100.0..3600.0) return@mapNotNull null
        HealthSample(span.startEpochSeconds + seconds / 2, secondsPerMile)
    }.sortedBy { it.epochSeconds }
    val heart = detail.heart.sortedBy { it.epochSeconds }
    val available = pace.size > 1 || heart.size > 1 || elevation.size > 1 || route.size > 1

    fun fraction(at: Long): Float = ((at - run.startEpochSeconds).toFloat() / duration).coerceIn(0f, 1f)

    fun time(fraction: Float): Long = run.startEpochSeconds + (fraction.coerceIn(0f, 1f).toDouble() * duration).roundToLong()

    fun point(at: Long): RoutePoint? = nearest(route, at, TRACK_TOLERANCE_SECONDS) { requireNotNull(it.epochSeconds) }

    fun value(samples: List<HealthSample>, at: Long): Double? = nearest(samples, at, if (samples === heart) HEART_TOLERANCE_SECONDS else TRACK_TOLERANCE_SECONDS) { it.epochSeconds }?.value

    private fun <T> nearest(samples: List<T>, at: Long, limit: Long, stamp: (T) -> Long): T? {
        val found = samples.binarySearch { stamp(it).compareTo(at) }
        if (found >= 0) return samples[found]
        val index = -found - 1
        return listOfNotNull(samples.getOrNull(index - 1), samples.getOrNull(index))
            .minByOrNull { abs(stamp(it) - at) }?.takeIf { abs(stamp(it) - at) <= limit }
    }
}
