package com.meticulouscreations.homesafe.fitness.ui.movement

import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.unit.dp
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

/** A line from a fixed name to a moving muscle. Only its route can change, never its endpoints. */
internal class MuscleLeader(val from: Offset, val target: Offset, val color: Color, val alpha: Float = 1f) {
    var bend: Offset = target
    var connected = true

    fun crosses(a: Offset, b: Offset): Boolean = intersect(a, b, from, bend) || (bend != target && intersect(a, b, bend, target))
}

private fun side(a: Offset, b: Offset, p: Offset) = (b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x)

// Touching at a shared bend is just as ambiguous as crossing halfway down a segment.
private fun intersect(a: Offset, b: Offset, c: Offset, d: Offset): Boolean {
    if (max(a.x, b.x) < min(c.x, d.x) || max(c.x, d.x) < min(a.x, b.x)) return false
    if (max(a.y, b.y) < min(c.y, d.y) || max(c.y, d.y) < min(a.y, b.y)) return false
    return side(a, b, c) * side(a, b, d) <= 0f && side(c, d, a) * side(c, d, b) <= 0f
}

/** Give the nearer dots a direct line. A longer line can pass around a nearer dot when the
 * targets change order, without the two names swapping rows in the middle of the animation. */
internal fun routeLeaders(lines: MutableList<MuscleLeader>, clearance: Float) {
    lines.sortBy { abs(it.from.x - it.target.x) }
    // Occasionally several short leaders fence a dot in. Give that dot first choice and
    // route the others around it. Bound retries for extremely dense anatomy plates.
    var retries = lines.size
    var i = 0
    while (i < lines.size) {
        val line = lines[i]
        line.bend = line.target
        line.connected = line.route(lines, i, clearance, clearance * DOT_MARGIN) || line.route(lines, i, clearance, 0f)
        if (!line.connected && retries > 0) {
            lines.add(0, lines.removeAt(i))
            retries--
            i = 0
        } else {
            // Coincident targets have no disjoint path. Keep the dot and name in that case.
            i++
        }
    }
}

private const val DOT_MARGIN = 0.6f

private fun MuscleLeader.route(lines: List<MuscleLeader>, index: Int, radius: Float, margin: Float): Boolean {
    fun clear(a: Offset, b: Offset) = (0 until index).none { lines[it].blocks(a, b, margin) }
    if (clear(from, target)) return true
    var shortest = Float.POSITIVE_INFINITY
    for (j in 0 until index) {
        val other = lines[j]
        fun tryBend(point: Offset) {
            val length = (from - point).getDistance() + (point - target).getDistance()
            if (length < shortest && clear(from, point) && clear(point, target)) {
                bend = point
                shortest = length
            }
        }
        for (direction in AROUND_DOT) {
            val step = direction * radius
            tryBend(other.target + step)
            tryBend(other.target + step * 2f)
            if (other.bend != other.target) tryBend(other.bend + step)
        }
        val last = other.target - if (other.bend == other.target) other.from else other.bend
        tryBend(other.target + last * (radius / last.getDistance().coerceAtLeast(1f)))
    }
    return shortest.isFinite()
}

private fun MuscleLeader.blocks(a: Offset, b: Offset, margin: Float): Boolean {
    if (!connected) return false
    if (crosses(a, b)) return true
    if (margin <= 0f) return false
    return nearSegment(a, b, target, margin) || (bend != target && nearSegment(a, b, bend, margin / 2f))
}

private fun nearSegment(a: Offset, b: Offset, p: Offset, margin: Float): Boolean {
    val d = b - a
    if (d == Offset.Zero) return (a - p).getDistanceSquared() < margin * margin
    val ratio = ((p.x - a.x) * d.x + (p.y - a.y) * d.y) / d.getDistanceSquared()
    return (a + d * ratio.coerceIn(0f, 1f) - p).getDistanceSquared() < margin * margin
}

private val AROUND_DOT = listOf(
    Offset(1f, 0f),
    Offset(1f, 1f),
    Offset(0f, 1f),
    Offset(-1f, 1f),
    Offset(-1f, 0f),
    Offset(-1f, -1f),
    Offset(0f, -1f),
    Offset(1f, -1f),
)

internal fun DrawScope.drawLeaders(lines: MutableList<MuscleLeader>, background: Color, opacity: Float) {
    routeLeaders(lines, 5.dp.toPx())
    for (line in lines) {
        if (!line.connected) continue
        val color = line.color.copy(alpha = opacity * line.alpha)
        drawLine(color, line.from, line.bend, 1.dp.toPx())
        if (line.bend != line.target) drawLine(color, line.bend, line.target, 1.dp.toPx())
    }
    for (line in lines) {
        drawCircle(background, 2.6.dp.toPx(), line.target, alpha = line.alpha)
        drawCircle(line.color, 1.8.dp.toPx(), line.target, alpha = line.alpha)
    }
}
