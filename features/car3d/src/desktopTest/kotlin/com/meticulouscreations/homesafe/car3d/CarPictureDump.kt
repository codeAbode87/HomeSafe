package com.meticulouscreations.homesafe.car3d

import java.awt.image.BufferedImage
import java.awt.image.ConvolveOp
import java.awt.image.Kernel
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import javax.imageio.ImageIO
import kotlin.math.roundToInt
import kotlin.test.Test

/**
 * The pictures the app shows without a GPU of its own, drawn by the renderer itself: each car's
 * poster, chase view and sheet of map frames. Only with `CAR_PICTURES` and `CAR_DUMP_DIR` set (tools/car-model/pack.sh).
 */
class CarPictureDump {
    @Test
    fun dump() {
        val out = System.getenv("CAR_DUMP_DIR")?.let(::File)?.takeIf { System.getenv("CAR_PICTURES") != null } ?: return
        val pack = File(System.getenv("CAR_PACK_DIR") ?: error("CAR_PACK_DIR"))
        out.mkdirs()
        val offscreen = MacOffscreen(requestedSamples = 4, supersample = 2)
        val gl = DesktopGl()
        for (model in CarModel.entries) {
            val key = if (model == CarModel.BLUE_PERFORMANCE) "blue" else "red"
            val scene = CarScene(gl, model.look, loadAssets(pack, model), HIGH_TIER)
            write(render(offscreen, scene, POSTER_WIDTH, POSTER_HEIGHT, CarCamera(CarOrbitState.START_AZIMUTH, CarOrbitState.START_ELEVATION)), File(out, "poster_$key.png"))
            // Looking down the road. A square crop keeps the driver view sharp on tall screens.
            val chase = CarCamera(180f, 12f, zoom = 1.52f)
            val unlit = render(offscreen, scene, POSTER_HEIGHT, POSTER_HEIGHT, chase)
            val lit = render(offscreen, scene, POSTER_HEIGHT, POSTER_HEIGHT, chase, runningLights = true)
            write(lampBloom(unlit, lit), File(out, "chase_$key.png"))
            val sheet = BufferedImage(CELL * COLUMNS, CELL * (FRAMES / COLUMNS), BufferedImage.TYPE_INT_ARGB)
            for (frame in 0 until FRAMES) {
                // Heading clockwise from north on a north-up map, seen from the south: the car's
                // nose is its -Y, and azimuth 0 looks straight at it.
                val heading = 360f * frame / FRAMES
                val cell = render(offscreen, scene, CELL, CELL, CarCamera(180f + heading, MAP_ELEVATION, MAP_ZOOM))
                sheet.createGraphics().apply { drawImage(cell, frame % COLUMNS * CELL, frame / COLUMNS * CELL, null) }.dispose()
            }
            write(sheet, File(out, "map_$key.png"))
            scene.release()
        }
        offscreen.close()
    }

    /** Scatter only the light emitted by the running lights, leaving red paint and chrome alone. */
    private fun lampBloom(unlit: BufferedImage, lit: BufferedImage): BufferedImage {
        val mask = BufferedImage(lit.width, lit.height, BufferedImage.TYPE_BYTE_GRAY)
        for (y in 0 until lit.height) {
            // In this centred rear view the guides are symmetric. Where a studio
            // highlight already saturates one lens, measure the opposite one.
            fun emitted(x: Int) = (lit.getRGB(x, y) shr 16 and 255) - (unlit.getRGB(x, y) shr 16 and 255)
            for (x in 0 until lit.width / 2) {
                val other = lit.width - 1 - x
                val red = maxOf(0, emitted(x), emitted(other))
                mask.raster.setSample(x, y, 0, red)
                mask.raster.setSample(other, y, 0, red)
            }
        }
        // Two separable passes keep the cost linear in the width of the glow.
        fun blur(size: Int): BufferedImage {
            val weights = FloatArray(size) { i -> (size / 2 + 1 - kotlin.math.abs(i - size / 2)).toFloat() }
            val total = weights.sum()
            for (i in weights.indices) weights[i] /= total
            val across = ConvolveOp(Kernel(size, 1, weights)).filter(mask, null)
            return ConvolveOp(Kernel(1, size, weights)).filter(across, null)
        }
        val core = blur(15).raster
        val halo = blur(63).raster
        for (y in 0 until lit.height) {
            for (x in 0 until lit.width) {
                val glow = 2 * core.getSample(x, y, 0) + 3 * halo.getSample(x, y, 0)
                if (glow == 0) continue
                val pixel = lit.getRGB(x, y)
                val red = ((pixel shr 16 and 255) + glow).coerceAtMost(255)
                val green = ((pixel shr 8 and 255) + glow / 13).coerceAtMost(255)
                lit.setRGB(x, y, (pixel and 0xff0000ff.toInt()) or (red shl 16) or (green shl 8))
            }
        }
        return lit
    }

    private fun render(offscreen: MacOffscreen, scene: CarScene, width: Int, height: Int, camera: CarCamera, runningLights: Boolean = false): BufferedImage {
        offscreen.resize(width, height)
        val pixels = ByteBuffer.allocateDirect(width * height * 4).order(ByteOrder.nativeOrder())
        offscreen.render(pixels) { w, h -> scene.draw(w, h, camera, runningLights = runningLights) }
        val image = BufferedImage(width, height, BufferedImage.TYPE_INT_ARGB)
        for (y in 0 until height) {
            for (x in 0 until width) {
                val i = (y * width + x) * 4
                val a = pixels.get(i + 3).toInt() and 0xff
                fun straight(v: Int) = if (a == 0) 0 else minOf(255, (v and 0xff) * 255 / a)
                // The soft cast shadow extends off the crop in tight shots. Fade it at
                // the boundary so a square edge cannot show on asphalt or on a map tile.
                val edge = minOf(minOf(x, width - 1 - x), minOf(y, height - 1 - y))
                val t = (edge / (0.09f * minOf(width, height))).coerceAtMost(1f)
                val alpha = if (a == 255) a else (a * t * t * (3f - 2f * t)).roundToInt()
                image.setRGB(x, y, (alpha shl 24) or (straight(pixels.get(i).toInt()) shl 16) or (straight(pixels.get(i + 1).toInt()) shl 8) or straight(pixels.get(i + 2).toInt()))
            }
        }
        return image
    }

    private fun write(image: BufferedImage, file: File) {
        ImageIO.write(image, "png", file)
    }

    private fun loadAssets(pack: File, model: CarModel): CarAssets {
        val wheels = model.look.wheels
        val front = CarMeshFile(File(pack, "wheel_${wheels}_front_high.car").readBytes())
        val rear = if (model.look.rearWheelsDiffer) CarMeshFile(File(pack, "wheel_${wheels}_rear_high.car").readBytes()) else front
        return CarAssets(
            body = CarMeshFile(File(pack, "body_high.car").readBytes()),
            frontWheel = front,
            rearWheel = rear,
            environment = CarEnvironmentFile(File(pack, "day_high.env").readBytes()),
            shadow = File(pack, "shadow.bin").readBytes(),
            shadowSize = 512,
        )
    }

    private companion object {
        const val POSTER_WIDTH = 1280
        const val POSTER_HEIGHT = 800
        const val CELL = 320 // twice what the app's sheet keeps: pack_pictures.py halves it
        const val FRAMES = 72
        const val COLUMNS = 9
        const val MAP_ELEVATION = 58f
        const val MAP_ZOOM = 1.02f
    }
}
