package com.meticulouscreations.homesafe.car3d

import androidx.compose.runtime.Immutable

/** A surface: the numbers [CarShaders.SURFACE] takes, in linear colour. */
@Immutable
internal data class Surface(
    val base: Rgb,
    val metal: Float = 0f,
    val roughness: Float = 0.5f,
    val coat: Float = 0f,
    val coatRoughness: Float = 0.03f,
    val flake: Rgb = Rgb(0f, 0f, 0f),
    val flakeAmount: Float = 0f,
    val emissive: Rgb = Rgb(0f, 0f, 0f),
    /** Below 1, a part the wheel arch would otherwise put in the dark still shows its shape. */
    val occlusionPower: Float = 1f,
    /** The light guides store their emission profile in the vertex lighting channel. */
    val vertexEmission: Boolean = false,
)

@Immutable
internal data class Rgb(val r: Float, val g: Float, val b: Float)

private fun rgb(r: Double, g: Double, b: Double) = Rgb(r.toFloat(), g.toFloat(), b.toFloat())

private fun grey(v: Double) = rgb(v, v, v)

/** Which of the household's two cars. What differs between them is colour, wheels and height. */
enum class CarModel(internal val look: CarLook) {
    /** 2023 Model Y Performance in Deep Blue Metallic: Überturbines, red calipers, black cabin. */
    BLUE_PERFORMANCE(
        CarLook(
            wheels = "uberturbine",
            frontTrack = 1.646f,
            rearTrack = 1.630f,
            rearRadius = 0.363f,
            rideHeight = -0.015f,
            sensors = false,
            spoiler = true,
            badgeUnderline = true,
            paint = Surface(
                base = rgb(0.004, 0.023, 0.129),
                metal = 0.70f,
                roughness = 0.208f,
                coat = 1f,
                coatRoughness = 0.03f,
                flake = rgb(0.016, 0.097, 0.391),
                flakeAmount = 0.15f,
            ),
            rim = Surface(base = rgb(0.053, 0.054, 0.058), metal = 0.79f, roughness = 0.28f, occlusionPower = 0.24f),
            hub = Surface(base = rgb(0.07, 0.07, 0.074), metal = 0.5f, roughness = 0.4f, occlusionPower = 0.4f),
            caliper = Surface(base = rgb(0.55, 0.012, 0.018), roughness = 0.3f, coat = 1f, occlusionPower = 0.35f),
            seat = Surface(base = grey(0.057), roughness = 0.45f, occlusionPower = 0.28f),
        ),
    ),

    /** 2022 Model Y Long Range in Red Multi-Coat: black Induction wheels, black cabin. */
    RED_LONG_RANGE(
        CarLook(
            wheels = "induction",
            frontTrack = 1.636f,
            rearTrack = 1.636f,
            rearRadius = 0.356f,
            rideHeight = 0f,
            sensors = true,
            spoiler = false,
            badgeUnderline = false,
            paint = Surface(
                base = rgb(0.40, 0.003, 0.028),
                metal = 0.70f,
                roughness = 0.208f,
                coat = 1f,
                coatRoughness = 0.03f,
                flake = rgb(0.72, 0.008, 0.082),
                flakeAmount = 0.18f,
            ),
            rim = Surface(base = grey(0.112), metal = 0.84f, roughness = 0.224f, occlusionPower = 0.22f),
            hub = Surface(base = grey(0.047), metal = 0.5f, roughness = 0.4f, occlusionPower = 0.4f),
            caliper = Surface(base = grey(0.03), roughness = 0.4f),
            seat = Surface(base = grey(0.057), roughness = 0.45f, occlusionPower = 0.28f),
        ),
    ),
}

/** Which model a household car is. The relay only knows names: Andrew's is the blue one. */
fun carModelFor(id: String, name: String): CarModel =
    if ("andrew" in id.lowercase() || "andrew" in name.lowercase()) CarModel.BLUE_PERFORMANCE else CarModel.RED_LONG_RANGE

@Immutable
internal data class CarLook(
    val wheels: String,
    val frontTrack: Float,
    val rearTrack: Float,
    val rearRadius: Float,
    val rideHeight: Float,
    val sensors: Boolean,
    val spoiler: Boolean,
    val badgeUnderline: Boolean,
    val paint: Surface,
    val rim: Surface,
    val hub: Surface,
    val caliper: Surface,
    val seat: Surface,
) {
    val rearWheelsDiffer: Boolean get() = rearRadius != FRONT_RADIUS

    companion object {
        // Both the 255/40R20 and the 255/35R21 have the same nominal radius to the millimetre.
        const val FRONT_RADIUS = 0.356f
    }
}

/** A window or lens: how much of each colour it lets through. */
internal val GLASS_TINTS: Map<String, Rgb> = mapOf(
    "windshield" to rgb(0.136, 0.145, 0.154),
    "front_door_glass" to rgb(0.114, 0.121, 0.13),
    "rear_door_glass" to rgb(0.074, 0.081, 0.089),
    "rear_side_glass" to rgb(0.074, 0.081, 0.089),
    "rear_glass" to rgb(0.042, 0.046, 0.049),
    "head_lens" to grey(1.0),
    "tail_outer_lens" to rgb(0.92, 0.80, 0.80),
)

/** Everything but the paint, which is each car's own. Names are the materials in tools/car-model/build.py. */
@Suppress("MagicNumber") // Each row specifies the optical properties of one material.
internal fun CarLook.surface(part: String, runningLights: Boolean = false): Surface = when (part) {
    "paint" -> paint
    "rim" -> rim
    "rim_recess" -> Surface(grey(0.014), metal = 0.75f, roughness = 0.37f, occlusionPower = 0.6f)
    "intake" -> Surface(grey(0.002), metal = 0.98f, roughness = 0.73f)
    "grille" -> Surface(grey(0.011), metal = 0.88f, roughness = 0.51f)
    "lamp_chrome" -> Surface(grey(0.092), metal = 0.82f, roughness = 0.30f, occlusionPower = 0.3f)
    "hub" -> hub
    "caliper" -> caliper
    "seat" -> seat
    "plate" -> Surface(rgb(0.34, 0.38, 0.42), roughness = 0.38f)
    "badge_underline" -> Surface(rgb(0.6, 0.012, 0.018), roughness = 0.2f, coat = 1f)
    "sensor_ring" -> Surface(grey(0.01), roughness = 0.5f)
    "tyre_lettering" -> Surface(grey(0.03), roughness = 0.42f, occlusionPower = 0.5f)
    "spoiler" -> Surface(grey(0.012), metal = 0.2f, roughness = 0.16f, coat = 1f)
    "black_metal" -> Surface(grey(0.02), metal = 0.2f, roughness = 0.4f)
    "plastic" -> Surface(grey(0.012), roughness = 0.62f)
    "gloss_black" -> Surface(grey(0.004), metal = 0.8f, roughness = 0.31f)
    "gloss_black_trim" -> Surface(grey(0.005), roughness = 0.24f, coat = 0.19f)
    "mirror" -> Surface(grey(0.9), metal = 1f, roughness = 0.02f)
    "chrome" -> Surface(grey(0.9), metal = 1f, roughness = 0.05f)
    "lamp_silver" -> Surface(rgb(0.31, 0.32, 0.33), metal = 0.7f, roughness = 0.31f, emissive = grey(0.055), occlusionPower = 0.25f)
    "light_trim" -> Surface(grey(0.041), metal = 0.78f, roughness = 0.32f, emissive = grey(0.014), occlusionPower = 0.25f)
    "smoked_chrome" -> Surface(rgb(0.031, 0.034, 0.039), metal = 0.84f, roughness = 0.39f, occlusionPower = 0.5f)
    "lamp_housing" -> Surface(rgb(0.005, 0.006, 0.009), metal = 0.96f, roughness = 0.39f, occlusionPower = 0.3f)
    "drl" -> Surface(grey(0.43), emissive = rgb(3.68, 3.70, 3.74), vertexEmission = true)
    "projector" -> Surface(grey(0.007), metal = 0.91f, roughness = 0.22f, coat = 0.04f, occlusionPower = 0.3f)
    "valance" -> Surface(grey(0.016), roughness = 0.58f, occlusionPower = 0.35f)
    "cabin" -> Surface(grey(0.018), roughness = 0.6f, occlusionPower = 0.3f)
    "tail_red", "tail_red_2" -> Surface(rgb(0.36, 0.005, 0.012), metal = 0.58f, roughness = 0.24f, coat = 0.18f, emissive = if (runningLights) rgb(1.65, 0.016, 0.004) else rgb(0.24, 0.002, 0.003), occlusionPower = 0.4f)
    "amber" -> Surface(rgb(0.89, 0.21, 0.012), roughness = 0.18f, coat = 1f, occlusionPower = 0.5f)
    "reflector" -> Surface(rgb(0.42, 0.012, 0.012), roughness = 0.15f, coat = 1f, occlusionPower = 0.5f)
    "tail_dark" -> Surface(rgb(0.048, 0.002, 0.004), metal = 0.83f, roughness = 0.31f, coat = 0.09f)
    "rubber" -> Surface(grey(0.020), roughness = 0.69f, occlusionPower = 0.5f)
    "disc" -> Surface(rgb(0.3, 0.3, 0.31), metal = 1f, roughness = 0.45f, occlusionPower = 0.6f)
    "rim_lip" -> Surface(grey(0.012), roughness = 0.25f, coat = 0.5f, occlusionPower = 0.4f)
    else -> Surface(grey(0.03), roughness = 0.5f)
}
