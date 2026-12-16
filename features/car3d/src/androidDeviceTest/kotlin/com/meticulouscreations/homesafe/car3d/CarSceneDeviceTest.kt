package com.meticulouscreations.homesafe.car3d

import android.opengl.EGL14
import android.opengl.EGLConfig
import android.opengl.EGLExt
import android.opengl.GLES30
import androidx.test.ext.junit.runners.AndroidJUnit4
import kotlinx.coroutines.runBlocking
import org.junit.Test
import org.junit.runner.RunWith
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.test.assertTrue

/** The car's shaders compile on a real GLES 3 driver, and it draws: there is no other way to know. */
@RunWith(AndroidJUnit4::class)
class CarSceneDeviceTest {
    @Test
    fun drawsTheCarOffscreen() {
        val display = EGL14.eglGetDisplay(EGL14.EGL_DEFAULT_DISPLAY)
        val version = IntArray(2)
        EGL14.eglInitialize(display, version, 0, version, 1)
        val attributes = intArrayOf(
            EGL14.EGL_RENDERABLE_TYPE, EGLExt.EGL_OPENGL_ES3_BIT_KHR,
            EGL14.EGL_SURFACE_TYPE, EGL14.EGL_PBUFFER_BIT,
            EGL14.EGL_RED_SIZE, 8, EGL14.EGL_GREEN_SIZE, 8, EGL14.EGL_BLUE_SIZE, 8, EGL14.EGL_ALPHA_SIZE, 8,
            EGL14.EGL_DEPTH_SIZE, 24,
            EGL14.EGL_NONE,
        )
        val configs = arrayOfNulls<EGLConfig>(1)
        val count = IntArray(1)
        assertTrue(EGL14.eglChooseConfig(display, attributes, 0, configs, 0, 1, count, 0) && count[0] > 0, "no GLES 3 config")
        val context = EGL14.eglCreateContext(display, configs[0], EGL14.EGL_NO_CONTEXT, intArrayOf(EGL14.EGL_CONTEXT_CLIENT_VERSION, 3, EGL14.EGL_NONE), 0)
        val surface = EGL14.eglCreatePbufferSurface(display, configs[0], intArrayOf(EGL14.EGL_WIDTH, SIZE, EGL14.EGL_HEIGHT, SIZE, EGL14.EGL_NONE), 0)
        EGL14.eglMakeCurrent(display, surface, surface, context)
        try {
            for (model in CarModel.entries) {
                val assets = runBlocking { loadCarAssets(model) }
                val scene = CarScene(AndroidGl(), model.look, assets, carTier)
                val parked = CarCamera(CarOrbitState.START_AZIMUTH, CarOrbitState.START_ELEVATION)
                scene.draw(SIZE, SIZE, parked)
                val pixels = ByteBuffer.allocateDirect(SIZE * SIZE * 4).order(ByteOrder.nativeOrder())
                GLES30.glReadPixels(0, 0, SIZE, SIZE, GLES30.GL_RGBA, GLES30.GL_UNSIGNED_BYTE, pixels)
                var solid = 0
                for (i in 0 until SIZE * SIZE) if (pixels.get(i * 4 + 3).toInt() and 0xff == 0xff) solid++
                assertTrue(solid > SIZE * SIZE / 20, "${model.name} covered only $solid pixels of ${SIZE * SIZE}")
                // The studio has a translucent ground and a reflection. The same view
                // on asphalt must keep its transparent background and contact shadow.
                fun groundCoverage(): Int = (0 until SIZE * SIZE / 3).count { pixels.get(it * 4 + 3).toInt() != 0 }
                val street = groundCoverage()
                scene.draw(SIZE, SIZE, parked, showroomFloor = true)
                pixels.rewind()
                GLES30.glReadPixels(0, 0, SIZE, SIZE, GLES30.GL_RGBA, GLES30.GL_UNSIGNED_BYTE, pixels)
                assertTrue(groundCoverage() > street, "The studio floor did not appear for ${model.name}")
                // The near bumper is lowest in the frame at intermediate elevations.
                // Check a wide viewer as well as the square map and portrait viewer.
                for ((width, height, camera) in listOf(
                    Triple(SIZE, SIZE * 2 / 5, CarCamera(15f, 35f)),
                    Triple(SIZE / 2, SIZE, CarCamera(75f, 3f)),
                    Triple(SIZE, SIZE, CarCamera(180f, 58f, zoom = 1.02f)),
                )) {
                    scene.draw(width, height, camera)
                    pixels.rewind()
                    GLES30.glReadPixels(0, 0, width, height, GLES30.GL_RGBA, GLES30.GL_UNSIGNED_BYTE, pixels)
                    fun solidAt(x: Int, y: Int) = pixels.get((y * width + x) * 4 + 3).toInt() and 0xff == 0xff
                    assertTrue(solidAt(width / 2, height / 2))
                    assertTrue((0 until width).none { solidAt(it, 0) || solidAt(it, height - 1) })
                    assertTrue((0 until height).none { solidAt(0, it) || solidAt(width - 1, it) })
                }
                scene.release()
            }
        } finally {
            EGL14.eglMakeCurrent(display, EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_CONTEXT)
            EGL14.eglDestroySurface(display, surface)
            EGL14.eglDestroyContext(display, context)
        }
    }

    private companion object {
        const val SIZE = 256
    }
}
