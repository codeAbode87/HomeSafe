package com.meticulouscreations.homesafe.car3d

import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.sin
import kotlin.math.sqrt
import kotlin.math.tan

/** Where the viewer stands: angles round the car and how far back, as a fraction of the framing distance. */
internal data class CarCamera(
    val azimuthDegrees: Float,
    val elevationDegrees: Float,
    val zoom: Float = 1f,
    val eye: FloatArray? = null,
    val target: FloatArray? = null,
    val lensMillimetres: Float? = null,
    val rollRadians: Float = 0f,
)

/** The bytes one car needs, read off disk on any thread. The scene turns them into GPU objects. */
internal class CarAssets(
    val body: CarMeshFile,
    val frontWheel: CarMeshFile,
    val rearWheel: CarMeshFile,
    val environment: CarEnvironmentFile,
    val shadow: ByteArray,
    val shadowSize: Int,
)

/**
 * One car, drawn by [draw]. Made and used on the thread holding the GL context: it owns the GPU's
 * copy of [assets], and [release] gives it back.
 */
internal class CarScene(private val gl: Gl, private val look: CarLook, private val assets: CarAssets, private val tier: CarTier) {
    private class Program(val id: Int, gl: Gl) {
        val viewProjection = gl.location(id, "uViewProjection")
        val model = gl.location(id, "uModel")
        val unit = gl.location(id, "uUnit")
        val environment = gl.location(id, "uEnvironment")
        val levels = gl.location(id, "uLevels")
        val exposure = gl.location(id, "uExposure")
        val camera = gl.location(id, "uCamera")
        val harmonics = gl.location(id, "uHarmonics")
        val skyTurn = gl.location(id, "uSkyTurn")
    }

    private class Draw(val mesh: GlMesh, val name: String)

    private val surfaceProgram = Program(gl.program(CarShaders.VERTEX, CarShaders.SURFACE), gl)
    private val glassProgram = Program(gl.program(CarShaders.VERTEX, CarShaders.GLASS), gl)
    private val shadowProgram = gl.program(CarShaders.SHADOW_VERTEX, CarShaders.SHADOW)
    private val base = gl.location(surfaceProgram.id, "uBase")
    private val metal = gl.location(surfaceProgram.id, "uMetal")
    private val roughness = gl.location(surfaceProgram.id, "uRoughness")
    private val coat = gl.location(surfaceProgram.id, "uCoat")
    private val coatRoughness = gl.location(surfaceProgram.id, "uCoatRoughness")
    private val flake = gl.location(surfaceProgram.id, "uFlake")
    private val flakeAmount = gl.location(surfaceProgram.id, "uFlakeAmount")
    private val emissive = gl.location(surfaceProgram.id, "uEmissive")
    private val vertexLight = gl.location(surfaceProgram.id, "uVertexLight")
    private val tint = gl.location(glassProgram.id, "uTint")
    private val side = gl.location(glassProgram.id, "uSide")
    private val shadowViewProjection = gl.location(shadowProgram, "uViewProjection")
    private val shadowHalfSize = gl.location(shadowProgram, "uHalfSize")
    private val shadowTexture = gl.location(shadowProgram, "uShadow")
    private val shadowStrength = gl.location(shadowProgram, "uStrength")
    private val shadowTurn = gl.location(shadowProgram, "uSkyTurn")
    private val shadowFloor = gl.location(shadowProgram, "uFloor")

    private fun meshes(file: CarMeshFile) = file.parts.map { part ->
        Draw(gl.mesh(file.data, part.vertexOffset, part.vertexBytes, part.indexOffset, part.indexBytes, part.indexSize), part.name)
    }

    private val body = meshes(assets.body)
    private val panels = body.filter { draw ->
        draw.name !in GLASS_TINTS && when (draw.name) {
            "spoiler" -> look.spoiler
            "badge_underline" -> look.badgeUnderline
            "sensor_ring" -> look.sensors
            else -> true
        }
    }
    private val frontWheel = meshes(assets.frontWheel)
    private val rearWheel = if (assets.rearWheel === assets.frontWheel) frontWheel else meshes(assets.rearWheel)
    private val cube = gl.cube(assets.environment.size, assets.environment.levels, assets.environment.data, assets.environment.pixelsOffset)
    private val shadow = gl.texture(assets.shadowSize, assets.shadow)
    private val quad = gl.mesh(QUAD, 0, QUAD.size - 12, QUAD.size - 12, 12, 2)
    private val harmonics = harmonicsFor(assets.environment)

    fun draw(width: Int, height: Int, camera: CarCamera, exposure: Float = DEFAULT_EXPOSURE, showroomFloor: Boolean = false, runningLights: Boolean = false) {
        gl.viewport(width, height)
        gl.clear()
        val azimuth = camera.azimuthDegrees * PI.toFloat() / 180f
        val elevation = camera.elevationDegrees * PI.toFloat() / 180f
        val overhead = sin(elevation) * sin(elevation)
        val target = camera.target ?: orbitTarget(azimuth, overhead)
        // Match a short telephoto lens at street level and flatten the perspective
        // when looking down on the map. Resizing changes the crop, never the pose.
        val radius = 9.7f + 14f * overhead
        val eye = camera.eye ?: orbitEye(azimuth, elevation, radius / camera.zoom, target)
        val fovY = camera.lensMillimetres?.let { fovYFor(it, width, height) } ?: run {
            val halfSpan = max((2.65f + 0.14f * overhead) * height / width, 1.14f + 1.84f * sin(elevation))
            2f * kotlin.math.atan(halfSpan / radius) * 180f / PI.toFloat()
        }
        // Keep the depth range tight so millimetre trim stays distinct.
        val distance = sqrt(dot(eye, eye))
        val projection = perspective(fovY, width.toFloat() / height, max(0.1f, distance - 6f), distance + 6f)
        val viewProjection = multiply(projection, lookAt(eye, target, camera.rollRadians))

        gl.opaque()
        val bodyModel = translation(0f, 0f, look.rideHeight)
        // A virtual camera below z=0 reflects the lower body in the polished floor.
        // Keep the original depth test so the near wheels hide the far wheels.
        val horizontal = sqrt(eye[0] * eye[0] + eye[1] * eye[1])
        if (showroomFloor && eye[2] < horizontal * MAX_REFLECTION_SLOPE) {
            val reflected = viewProjection.copyOf()
            for (i in 8..11) reflected[i] = -reflected[i]
            drawSolid(reflected, floatArrayOf(eye[0], eye[1], -eye[2]), exposure, bodyModel)
        }
        drawSolid(viewProjection, eye, exposure, bodyModel, runningLights)

        gl.blended(depthWrites = false)
        gl.use(shadowProgram)
        gl.uniformMatrix(shadowViewProjection, viewProjection)
        val turn = kotlin.math.atan2(eye[0], -eye[1])
        gl.uniform2(shadowTurn, cos(turn), sin(turn))
        gl.uniform(shadowHalfSize, SHADOW_HALF_SIZE)
        gl.uniform(shadowStrength, SHADOW_STRENGTH)
        gl.uniform(shadowFloor, if (showroomFloor) 1f else 0f)
        gl.bindTexture(1, shadow)
        gl.uniformInt(shadowTexture, 1)
        gl.draw(quad)

        prepare(glassProgram, viewProjection, eye, exposure)
        gl.uniformMatrix(glassProgram.model, bodyModel)
        gl.uniform(glassProgram.unit, assets.body.unit)
        gl.uniform(side, BOTH_FACES)
        drawGlass(LENSES)
        // Back to front without sorting triangles: a sight line leaves the car through a pane's inner
        // face and enters through an outer one, so the inner faces go first and always show through.
        gl.uniform(side, FACES_SEEN_FROM_INSIDE)
        drawGlass(WINDOWS)
        // The outer ones nearest first, writing depth: the edge of a pane further off that faces the
        // viewer too would otherwise paint its tint over the near pane's reflection.
        gl.blended(depthWrites = true)
        gl.uniform(side, FACES_SEEN_FROM_OUTSIDE)
        drawGlass(if (eye[1] < 0f) WINDOWS else WINDOWS.asReversed())
    }

    private fun drawSolid(viewProjection: FloatArray, eye: FloatArray, exposure: Float, bodyModel: FloatArray, runningLights: Boolean = false) {
        prepare(surfaceProgram, viewProjection, eye, exposure)
        gl.uniformMatrix(surfaceProgram.model, bodyModel)
        gl.uniform(surfaceProgram.unit, assets.body.unit)
        val reflected = eye[2] < 0f
        panels.forEach { draw ->
            if (reflected && draw.name !in FLOOR_PANELS) return@forEach
            applySurface(look.surface(draw.name, runningLights))
            gl.draw(draw.mesh)
        }
        gl.uniform(surfaceProgram.unit, assets.frontWheel.unit)
        for (wheel in WHEELS) {
            val transform = wheelModel(wheel)
            gl.uniformMatrix(surfaceProgram.model, transform)
            (if (wheel.rear) rearWheel else frontWheel).forEach { draw ->
                if (reflected && draw.name != "rubber" && draw.name != "rim") return@forEach
                // Only the moving parts turn with the wheel. The caliper stays on
                // the trailing side of the front axle and leading side of the rear.
                val fixedBrake = wheel.turnedRound && draw.name == "caliper"
                if (fixedBrake) gl.uniformMatrix(surfaceProgram.model, wheelModel(wheel, fixedBrake = true))
                applySurface(look.surface(draw.name))
                gl.draw(draw.mesh)
                if (fixedBrake) gl.uniformMatrix(surfaceProgram.model, transform)
            }
        }
    }

    private fun drawGlass(names: List<String>) {
        for (name in names) {
            val draw = body.firstOrNull { it.name == name } ?: continue
            val color = GLASS_TINTS.getValue(name)
            gl.uniform(tint, color.r, color.g, color.b)
            gl.draw(draw.mesh)
        }
    }

    fun release() {
        gl.release(
            meshes = (body + frontWheel + rearWheel).map { it.mesh } + quad,
            textures = intArrayOf(shadow),
            cubes = intArrayOf(cube),
            programs = intArrayOf(surfaceProgram.id, glassProgram.id, shadowProgram),
        )
    }

    private fun prepare(program: Program, viewProjection: FloatArray, eye: FloatArray, exposure: Float) {
        gl.use(program.id)
        gl.uniformMatrix(program.viewProjection, viewProjection)
        gl.bindCube(0, cube)
        gl.uniformInt(program.environment, 0)
        gl.uniform(program.levels, assets.environment.levels.toFloat())
        gl.uniform(program.exposure, exposure)
        gl.uniform(program.camera, eye[0], eye[1], eye[2])
        val turn = kotlin.math.atan2(eye[0], -eye[1])
        gl.uniform2(program.skyTurn, cos(turn), sin(turn))
        gl.uniformVectors(program.harmonics, harmonics)
    }

    private fun applySurface(surface: Surface) {
        gl.uniform(base, surface.base.r, surface.base.g, surface.base.b)
        gl.uniform(metal, surface.metal)
        gl.uniform(roughness, surface.roughness)
        gl.uniform(coat, surface.coat)
        gl.uniform(coatRoughness, maxOf(surface.coatRoughness, tier.coatSoftness))
        gl.uniform(flake, surface.flake.r, surface.flake.g, surface.flake.b)
        gl.uniform(flakeAmount, surface.flakeAmount)
        gl.uniform(emissive, surface.emissive.r, surface.emissive.g, surface.emissive.b)
        gl.uniform2(vertexLight, surface.occlusionPower, if (surface.vertexEmission) 1f else 0f)
    }

    private fun wheelModel(wheel: Wheel, fixedBrake: Boolean = false): FloatArray {
        val halfTrack = (if (wheel.rear) look.rearTrack else look.frontTrack) / 2
        val m = translation(
            if (wheel.turnedRound) -halfTrack else halfTrack,
            if (wheel.rear) REAR_AXLE else FRONT_AXLE,
            if (wheel.rear) look.rearRadius else CarLook.FRONT_RADIUS,
        )
        if (wheel.turnedRound) {
            // A half turn around Z keeps the cap upright and the blade sweep intact.
            m[0] = -1f
            m[if (fixedBrake) Z_SCALE else Y_SCALE] = -1f
        }
        return m
    }

    private data class Wheel(val rear: Boolean, val turnedRound: Boolean)

    private companion object {
        const val MAX_REFLECTION_SLOPE = 0.72f
        const val ORBIT_TARGET_HEIGHT = 0.70f
        const val Y_SCALE = 5
        const val Z_SCALE = 10
        const val FRONT_AXLE = -1.5005f
        const val REAR_AXLE = 1.3895f
        const val DEFAULT_EXPOSURE = 1f
        const val SHADOW_HALF_SIZE = 4f
        const val SHADOW_STRENGTH = 0.96f
        const val BOTH_FACES = 0f
        const val FACES_SEEN_FROM_INSIDE = -1f
        const val FACES_SEEN_FROM_OUTSIDE = 1f

        val WHEELS = listOf(
            Wheel(rear = false, turnedRound = false),
            Wheel(rear = true, turnedRound = false),
            Wheel(rear = false, turnedRound = true),
            Wheel(rear = true, turnedRound = true),
        )

        val FLOOR_PANELS = setOf("paint", "valance", "plastic", "tail_red", "lamp_housing")

        /** Inner lenses before the outer: each shows through the next. */
        val LENSES = listOf("tail_outer_lens", "head_lens")
        val WINDOWS = listOf("windshield", "front_door_glass", "rear_door_glass", "rear_side_glass", "rear_glass")

        /** A quad in the shadow shader's corners: two shorts per corner in the mesh's layout, then its indices. */
        val QUAD: ByteArray = run {
            val corners = listOf(-1 to -1, 1 to -1, 1 to 1, -1 to 1)
            val bytes = ByteArray(corners.size * 12 + 12)
            corners.forEachIndexed { i, (x, y) ->
                bytes[i * 12] = x.toByte()
                bytes[i * 12 + 1] = if (x < 0) -1 else 0
                bytes[i * 12 + 2] = y.toByte()
                bytes[i * 12 + 3] = if (y < 0) -1 else 0
            }
            listOf(0, 1, 2, 0, 2, 3).forEachIndexed { i, index -> bytes[corners.size * 12 + i * 2] = index.toByte() }
            bytes
        }

        /** The file's coefficients are radiance about Z up; the shader's constants turn them into irradiance. */
        fun harmonicsFor(environment: CarEnvironmentFile): FloatArray = environment.harmonics

        fun orbitTarget(azimuth: Float, overhead: Float): FloatArray {
            // Offset the foreshortened end of the car at three-quarter angles.
            val shift = -0.18f * sin(2f * azimuth) * (1f - overhead)
            return floatArrayOf(shift * cos(azimuth), shift * sin(azimuth), ORBIT_TARGET_HEIGHT)
        }

        fun orbitEye(azimuth: Float, elevation: Float, distance: Float, target: FloatArray): FloatArray {
            // Azimuth 0 looks at the car's front from ahead of it (it faces -Y).
            return floatArrayOf(
                target[0] + distance * cos(elevation) * sin(azimuth),
                target[1] - distance * cos(elevation) * cos(azimuth),
                target[2] + distance * sin(elevation),
            )
        }

        fun fovYFor(lensMillimetres: Float, width: Int, height: Int): Float {
            val sensorHeight = 36f * height / width
            return 2f * kotlin.math.atan(sensorHeight / (2f * lensMillimetres)) * 180f / PI.toFloat()
        }

        fun translation(x: Float, y: Float, z: Float) = floatArrayOf(1f, 0f, 0f, 0f, 0f, 1f, 0f, 0f, 0f, 0f, 1f, 0f, x, y, z, 1f)

        fun perspective(fovYDegrees: Float, aspect: Float, near: Float, far: Float): FloatArray {
            val f = 1f / tan(fovYDegrees * PI.toFloat() / 360f)
            return floatArrayOf(
                f / aspect, 0f, 0f, 0f,
                0f, f, 0f, 0f,
                0f, 0f, (far + near) / (near - far), -1f,
                0f, 0f, 2f * far * near / (near - far), 0f,
            )
        }

        fun lookAt(eye: FloatArray, target: FloatArray, roll: Float): FloatArray {
            val f = normalized(floatArrayOf(target[0] - eye[0], target[1] - eye[1], target[2] - eye[2]))
            var s = normalized(cross(f, floatArrayOf(0f, 0f, 1f)))
            var u = cross(s, f)
            if (roll != 0f) {
                val c = cos(roll)
                val r = sin(roll)
                val turned = FloatArray(3) { c * s[it] + r * u[it] }
                u = FloatArray(3) { -r * s[it] + c * u[it] }
                s = turned
            }
            return floatArrayOf(
                s[0], u[0], -f[0], 0f,
                s[1], u[1], -f[1], 0f,
                s[2], u[2], -f[2], 0f,
                -dot(s, eye), -dot(u, eye), dot(f, eye), 1f,
            )
        }

        fun multiply(a: FloatArray, b: FloatArray) = FloatArray(16) { i ->
            val column = i / 4
            val row = i % 4
            (0..3).sumOf { (a[it * 4 + row] * b[column * 4 + it]).toDouble() }.toFloat()
        }

        fun normalized(v: FloatArray): FloatArray {
            val length = kotlin.math.sqrt(dot(v, v))
            return floatArrayOf(v[0] / length, v[1] / length, v[2] / length)
        }

        fun cross(a: FloatArray, b: FloatArray) = floatArrayOf(a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])

        fun dot(a: FloatArray, b: FloatArray) = a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
    }
}
