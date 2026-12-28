package com.meticulouscreations.homesafe.car3d

import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** Exercise the actual files, including the phone tier that the desktop viewer never loads. */
class CarGeometryTest {
    @Test
    fun bothTiersFitTheSameBodyAndPutEachTyreOnTheGround() {
        for (tier in listOf(HIGH_TIER, MOBILE_TIER)) {
            val body = tier.mesh("body")
            val names = body.parts.map { it.name }
            assertTrue(names.containsAll(GLASS_TINTS.keys + listOf("spoiler", "sensor_ring", "badge_underline", "drl", "lamp_chrome", "projector", "tail_red", "tail_red_2", "intake", "grille")))
            val length = body.extent("paint", axis = 1)
            assertEquals(4.751f, length.endInclusive - length.start, absoluteTolerance = 0.002f)
            assertEquals(1.624f, body.extent("gloss_black_trim", axis = 2).endInclusive, absoluteTolerance = 0.002f)
            val mirrors = body.extent("paint", axis = 0)
            assertEquals(2.129f, mirrors.endInclusive - mirrors.start, absoluteTolerance = 0.002f)
            // The lower lip is the forwardmost painted surface. Any grille bar
            // protruding through it breaks the bumper silhouette in profile.
            val grille = body.extent("grille", axis = 1)
            assertTrue(grille.start > length.start && grille.start < body.extent("intake", axis = 1).start)
            // Keep the lenses over the wings and the rear glass down to the lip of the hatch.
            assertTrue(body.extent("head_lens", axis = 1).endInclusive < -1.75f)
            for (axis in 0..2) {
                val lens = body.extent("head_lens", axis)
                for (material in listOf("drl", "light_trim", "smoked_chrome")) {
                    val part = body.extent(material, axis)
                    assertTrue(part.start in lens && part.endInclusive in lens, "$material outside $lens on axis $axis in ${tier.name}")
                }
            }
            assertTrue(body.extent("rear_glass", axis = 1).endInclusive in 1.98f..2.08f)
            for (model in CarModel.entries) {
                val look = model.look
                fun checkTyre(axle: String, radius: Float) {
                    val wheel = tier.mesh("wheel_${look.wheels}_$axle")
                    assertTrue(wheel.parts.map { it.name }.containsAll(listOf("rim", "rim_recess", "rim_lip")))
                    val tyre = wheel.extent("rubber", axis = 2)
                    assertEquals(-radius, tyre.start, absoluteTolerance = 0.001f)
                    assertEquals(radius, tyre.endInclusive, absoluteTolerance = 0.001f)
                }
                checkTyre("front", CarLook.FRONT_RADIUS)
                if (look.rearWheelsDiffer) checkTyre("rear", look.rearRadius)
            }
        }
    }

    @Test
    fun lightGuidesKeepTheirBrightCoresAndMirroredFalloff() {
        for (model in CarModel.entries) {
            assertTrue(model.look.surface("drl").vertexEmission)
        }
        for (tier in listOf(HIGH_TIER, MOBILE_TIER)) {
            val body = tier.mesh("body")
            val guide = body.parts.single { it.name == "drl" }
            val buffer = ByteBuffer.wrap(body.data).order(ByteOrder.LITTLE_ENDIAN)

            // Compare the packed output at matching positions, including the tapered ends.
            fun samples(side: Int) = (guide.vertexOffset until guide.indexOffset step 12).mapNotNull { offset ->
                val x = buffer.getShort(offset) * side
                if (x <= 0) return@mapNotNull null
                val position = Triple(x, buffer.getShort(offset + 2), buffer.getShort(offset + 4))
                position to buffer.getShort(offset + 6).toInt()
            }
            val left = samples(-1)
            assertEquals(left.groupingBy { it }.eachCount(), samples(1).groupingBy { it }.eachCount())
            val output = left.map { it.second / 32767f }
            assertTrue(output.min() in 0f..0.10f && output.max() in 0.8f..1f)
            assertTrue(output.distinct().size > 100)
        }
    }

    private fun CarTier.mesh(name: String): CarMeshFile {
        val directory = if (this == HIGH_TIER) File("src/desktopMain/resources/car") else File("../../resources/src/commonMain/composeResources/files/car")
        return CarMeshFile(directory.resolve("${name}_${this.name}.car").readBytes())
    }

    private fun CarMeshFile.extent(material: String, axis: Int): ClosedFloatingPointRange<Float> {
        val part = parts.single { it.name == material }
        val buffer = ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN)
        var low = Float.POSITIVE_INFINITY
        var high = Float.NEGATIVE_INFINITY
        for (offset in part.vertexOffset until part.indexOffset step 12) {
            val coordinate = buffer.getShort(offset + axis * 2) * unit
            low = minOf(low, coordinate)
            high = maxOf(high, coordinate)
        }
        return low..high
    }
}
