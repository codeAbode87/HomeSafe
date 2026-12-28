package com.meticulouscreations.homesafe.fitness

import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Color
import com.meticulouscreations.homesafe.fitness.ui.movement.FrameAnchor
import com.meticulouscreations.homesafe.fitness.ui.movement.MovementAnchors
import com.meticulouscreations.homesafe.fitness.ui.movement.MuscleLeader
import com.meticulouscreations.homesafe.fitness.ui.movement.SYNERGIST
import com.meticulouscreations.homesafe.fitness.ui.movement.blendAnchors
import com.meticulouscreations.homesafe.fitness.ui.movement.referenceAnchors
import com.meticulouscreations.homesafe.fitness.ui.movement.routeLeaders
import com.meticulouscreations.homesafe.fitness.ui.movement.setOut
import com.meticulouscreations.homesafe.fitness.ui.movement.visibleAnchor
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class MuscleLeaderTest {
    @Test
    fun aBentKneeCanReverseTwoTargetsWithoutChangingTheirNames() {
        val a = MuscleLeader(Offset(70f, 160f), Offset(188f, 208f), Color.Red)
        val b = MuscleLeader(Offset(70f, 187f), Offset(210f, 193f), Color.Yellow)
        val lines = mutableListOf(a, b)
        assertTrue(a.crosses(b.from, b.target))
        routeLeaders(lines, 5f)
        assertEquals(Offset(188f, 208f), a.target)
        assertEquals(Offset(210f, 193f), b.target)
        assertTrue(lines.all { it.connected })
        assertTrue(!crossed(lines))
    }

    @Test
    fun coincidentTargetsKeepTheirDotsWithoutDrawingOverlappingLines() {
        val target = Offset(120f, 120f)
        val lines = mutableListOf(
            MuscleLeader(Offset(40f, 85f), target, Color.Red),
            MuscleLeader(Offset(40f, 115f), target, Color.Yellow),
            MuscleLeader(Offset(40f, 155f), Offset(185f, 165f), Color.Green),
        )
        routeLeaders(lines, 5f)
        assertEquals(2, lines.count { it.target == target })
        assertEquals(2, lines.count { it.connected })
        assertTrue(!crossed(lines.filter { it.connected }))
    }

    @Test
    fun workingMusclesStayConnectedWithoutCrossingsThroughoutEachRep() {
        val failures = mutableListOf<String>()
        for ((kind, folder) in movementFolders) {
            val frames = MovementAnchors.parse(File(folder, "anchors.json").readText())
            for (width in listOf(300f, 360f, 412f, 640f)) {
                for (labelWidth in listOf(48f, 68f, 90f, null)) {
                    for (gap in listOf(5f, 11f)) { // Plain labels and forged labels with role gauges.
                        checkRep(width, frames, labelWidth, gap) { failures.add("$kind ${folder.name} $width $labelWidth $gap $it") }
                    }
                }
            }
        }
        assertTrue(failures.isEmpty(), "${failures.size} routing failures, first occurrences ${failures.distinctBy { it.substringBefore(" frame") }.take(12)}")
    }

    private fun checkRep(width: Float, frames: List<List<FrameAnchor>>, labelWidth: Float?, gap: Float, fail: (String) -> Unit) {
        val left = (width - 300f) / 2
        val at = Rect(left, 0f, left + 300f, 300f)
        val heads = frames.flatten().filter { it.role >= SYNERGIST }.map { it.head }.sortedBy { it.ordinal }.toSet()
        val labels = setOut(referenceAnchors(frames), heads, at, 300f, gap) { 22 }
        for ((i, frame) in frames.withIndex()) {
            val next = frames.getOrNull(i + 1) ?: frame
            for (mix in listOf(0f, 0.25f, 0.5f, 0.75f)) {
                val lines = mutableListOf<MuscleLeader>()
                for (label in labels) {
                    val a = frame.visibleAnchor(label.head, label.right)
                    val b = next.visibleAnchor(label.head, label.right)
                    val edge = (labelWidth ?: (48f + label.head.ordinal % 5 * 10f)) + 9f
                    val from = Offset(if (label.left) edge else width - edge, label.y)
                    blendAnchors(a, b, mix) { u, v, alpha ->
                        lines.add(MuscleLeader(from, Offset(left + u * 300f, v * 300f), Color.White, alpha))
                    }
                }
                routeLeaders(lines, 5f)
                if (lines.any { !it.connected } || crossed(lines)) fail("frame $i + $mix")
            }
        }
    }

    private fun crossed(lines: List<MuscleLeader>) = lines.any { a ->
        lines.any { b -> a !== b && (a.crosses(b.from, b.bend) || a.crosses(b.bend, b.target)) }
    }
}
