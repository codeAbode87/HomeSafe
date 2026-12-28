// The skyline, road and markers are drawn in proportional coordinates.
@file:Suppress("MagicNumber")

package com.meticulouscreations.homesafe.ui.screens

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.unit.dp
import com.meticulouscreations.homesafe.car3d.CarChaseView
import com.meticulouscreations.homesafe.car3d.CarModel
import com.meticulouscreations.homesafe.car3d.CarPoster
import com.meticulouscreations.homesafe.domain.model.CarLive
import com.meticulouscreations.homesafe.domain.model.HouseholdCar
import kotlin.random.Random

internal val StreetGround = Color(0xFF080F1C)
private val Ice = Color(0xFF98E7FF)
private val Amber = Color(0xFFFFBD78)

// A car can still be streaming battery data long after its last position fix.
internal fun HouseholdCar.drivingNow(now: Long): Boolean {
    val fix = lastSeen ?: return false
    return parked == null && !asleep && fix.moving && now - fix.atEpochSeconds in 0..CarLive.FRESH_SECONDS && live?.streaming(now) == true
}

/** Local to the pin. Nothing is drawn along a guessed route between telemetry samples. */
@Composable
internal fun CarBeacon(heading: Float?, driving: Boolean, selected: Boolean, due: Boolean, modifier: Modifier = Modifier) {
    val accent = if (due) Amber else Ice
    Canvas(modifier) {
        val r = size.minDimension / 2
        drawCircle(Brush.radialGradient(listOf(accent.copy(alpha = if (selected) 0.5f else 0.22f), Color.Transparent), radius = r))
        if (selected || due) {
            val stroke = Stroke(2.dp.toPx(), cap = StrokeCap.Round)
            repeat(4) { drawArc(accent, it * 90f + 14f, 62f, useCenter = false, style = stroke) }
        }
        if (driving && heading != null) {
            rotate(heading) {
                val nose = center.y - r * 0.73f
                val tip = nose - r * 0.85f
                val beam = Path().apply {
                    moveTo(center.x - r * 0.28f, nose)
                    lineTo(center.x - r * 0.64f, tip)
                    lineTo(center.x + r * 0.64f, tip)
                    lineTo(center.x + r * 0.28f, nose)
                    close()
                }
                drawPath(beam, Brush.verticalGradient(listOf(Color.Transparent, Ice.copy(alpha = 0.54f)), tip, nose))
                repeat(2) { i ->
                    val y = nose - r * (0.26f + 0.22f * i)
                    for (side in -1..1 step 2) {
                        drawLine(Ice.copy(alpha = 1f - i * 0.42f), Offset(center.x, y), Offset(center.x + side * r * 0.18f, y + r * 0.1f), 2.dp.toPx(), StrokeCap.Round)
                    }
                }
            }
        }
    }
}

/** A dusk diorama. Only the road furniture moves, so a drive never needs a live GL readback. */
@Composable
internal fun CarStreet(model: CarModel, driving: Boolean, modifier: Modifier = Modifier) {
    val travel = if (driving && !LocalInspectionMode.current) {
        rememberInfiniteTransition(label = "road").animateFloat(
            initialValue = 0f,
            targetValue = 1f,
            animationSpec = infiniteRepeatable(tween(1800, easing = LinearEasing)),
            label = "passing lights",
        )
    } else {
        null
    }
    BoxWithConstraints(modifier.clipToBounds(), contentAlignment = Alignment.Center) {
        val span = minOf(maxWidth, maxHeight * 1.02f)
        if (span <= 0.dp) return@BoxWithConstraints
        val carSize = if (driving) span * 0.84f else span
        val centreShift = maxHeight * 0.10f
        // Keep the chase image's full shadow above the telemetry on wide screens.
        val lift = if (driving) minOf(centreShift + span * 0.055f, (maxHeight - carSize) / 2) else centreShift
        Box(
            Modifier.fillMaxSize().drawWithCache {
                val horizon = size.height / 2 + centreShift.toPx() - span.toPx() * 0.28f
                val sky = Brush.verticalGradient(
                    0f to Color(0xFF0A1223),
                    0.45f to Color(0xFF223956),
                    0.75f to Color(0xFF886A86),
                    0.94f to Color(0xFFFD996E),
                    1f to Color(0xFFFFCA87),
                    endY = horizon,
                )
                val road = Brush.verticalGradient(
                    0f to Color(0xFF51546B),
                    0.45f to Color(0xFF272F43),
                    1f to StreetGround,
                    startY = horizon,
                    endY = size.height,
                )
                onDrawBehind {
                    drawRect(sky)
                    skyline(horizon, span.toPx())
                    drawRect(road, Offset(0f, horizon), Size(size.width, size.height - horizon))
                    if (!driving) curb(horizon, span.toPx())
                }
            },
        )
        if (driving) {
            // Isolate the advancing road from the city, HUD and car, which all stay still.
            Canvas(Modifier.fillMaxSize().graphicsLayer()) {
                highway(center.y + centreShift.toPx() - span.toPx() * 0.28f, span.toPx(), travel?.value ?: 0f)
            }
        }
        Canvas(Modifier.fillMaxSize()) {
            drawRect(Brush.verticalGradient(listOf(Color.Transparent, StreetGround), size.height * 0.86f, size.height))
        }
        val car = Modifier.offset(y = lift).size(carSize)
        if (driving) CarChaseView(model, car) else CarPoster(model, car)
    }
}

private fun DrawScope.glow(at: Offset, radius: Float, color: Color) {
    drawCircle(Brush.radialGradient(listOf(color, Color.Transparent), at, radius), radius, at)
}

private fun DrawScope.skyline(horizon: Float, span: Float) {
    val sun = Offset(center.x + span * 0.23f, horizon - span * 0.115f)
    glow(sun, span * 0.32f, Color(0x89FF9D58))
    drawCircle(Color(0xFFFFE1AC), span * 0.052f, sun)
    val random = Random(38)
    for (layer in 0..1) {
        var x = 0f
        val color = if (layer == 0) Color(0xFF805F73) else Color(0xFF34354D)
        while (x < size.width) {
            val w = span * (0.025f + random.nextFloat() * 0.065f)
            val h = span * (0.018f + random.nextFloat() * if (layer == 0) 0.117f else 0.065f)
            val roof = horizon - h
            drawRect(color, Offset(x, roof), Size(w + 1, h))
            if (random.nextBoolean()) drawRect(color, Offset(x + w * 0.3f, roof - w * 0.16f), Size(w * 0.5f, w * 0.18f))
            repeat(4) { i ->
                repeat(3) { j ->
                    if (random.nextFloat() < 0.3f) {
                        drawRect(Color(0x99FFCE8B), Offset(x + w * (i + 1) / 6, roof + h * (j + 1) / 4), Size(w * 0.08f, span * 0.003f))
                    }
                }
            }
            x += w
        }
    }
    drawLine(Color(0xFF131F31), Offset(0f, horizon), Offset(size.width, horizon), span * 0.016f)
}

private fun DrawScope.lamp(base: Offset, height: Float, side: Int) {
    val arm = Offset(base.x, base.y - height)
    val light = arm - Offset(side * height * 0.25f, height * 0.07f)
    val pole = Color(0xFF182337)
    drawLine(pole, base, arm, height * 0.027f)
    drawLine(pole, arm, light, height * 0.024f, StrokeCap.Round)
    glow(light, height * 0.28f, Color(0x7BFFA14F))
    glow(light, height * 0.08f, Amber)
    drawLine(Color(0xFFFFF6DF), light, light.copy(x = light.x + side * height * 0.09f), height * 0.027f, StrokeCap.Round)
}

private fun DrawScope.curb(horizon: Float, span: Float) {
    val edge = horizon + span * 0.075f
    drawRect(Color(0xFF34394F), Offset(0f, horizon), Size(size.width, edge - horizon))
    for (side in -1..1 step 2) {
        lamp(Offset(center.x + side * span * 0.42f, edge), span * 0.35f, side)
    }
    drawLine(Color(0xFF171F30), Offset(0f, edge), Offset(size.width, edge), span * 0.03f)
    drawLine(Color(0xFFAD98A0), Offset(0f, edge), Offset(size.width, edge), span * 0.012f)
    val pool = Offset(center.x, horizon + span * 0.33f)
    scale(1f, 0.37f, pool) { glow(pool, span * 0.72f, Color(0x8EA6BBDB)) }
    val stripe = horizon + span * 0.54f
    drawLine(Color(0x80FFB664), Offset(0f, stripe), Offset(size.width, stripe), span * 0.008f)
    drawLine(Color(0x80FFB664), Offset(0f, stripe + span * 0.02f), Offset(size.width, stripe + span * 0.02f), span * 0.008f)
}

private fun DrawScope.highway(horizon: Float, span: Float, travel: Float) {
    val vanishing = Offset(center.x, horizon)

    // Inverse depth projection. Each light spans two lane dashes. Wrap at a full period.
    fun depth(i: Float) = span / (1.05f + (i - travel) * 2.8f)
    for (side in -1..1 step 2) {
        fun at(d: Float, x: Float) = Offset(center.x + side * x * d, horizon + d)
        drawLine(Color(0xA9FFE3AB), vanishing, at(size.height, 1.95f), 2.dp.toPx())
        for (i in 12 downTo 1) {
            val d = depth(i.toFloat())
            lamp(at(d, 2.18f), d * 2.1f, side)
        }
        val dash = Path()
        for (i in 24 downTo 0) {
            val near = i * 0.5f
            if (near - travel <= -0.33f) continue
            val far = depth(near + 0.21f)
            val nearDepth = depth(near)
            dash.apply {
                reset()
                at(far, 0.86f).let { moveTo(it.x, it.y) }
                at(nearDepth, 0.86f).let { lineTo(it.x, it.y) }
                at(nearDepth, 0.91f).let { lineTo(it.x, it.y) }
                at(far, 0.91f).let { lineTo(it.x, it.y) }
                close()
            }
            drawPath(dash, Color(0xA3EAF2FA))
        }
        val tail = Offset(center.x + side * span * 0.18f, horizon + span * 0.54f)
        scale(0.55f, 1.6f, tail) { glow(tail, span * 0.13f, Color(0x78FF3939)) }
    }
    glow(vanishing, span * 0.2f, Color(0x5FFFBC7E))
}
