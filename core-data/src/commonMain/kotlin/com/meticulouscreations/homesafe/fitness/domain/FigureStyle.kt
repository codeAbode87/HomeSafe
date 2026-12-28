package com.meticulouscreations.homesafe.fitness.domain

import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.fitness_figure_female
import homesafe.shared.generated.resources.fitness_figure_forged_blurb
import homesafe.shared.generated.resources.fitness_figure_forged_label
import homesafe.shared.generated.resources.fitness_figure_male
import homesafe.shared.generated.resources.fitness_figure_stone_blurb
import homesafe.shared.generated.resources.fitness_figure_stone_label
import homesafe.shared.generated.resources.fitness_figure_true_3d_blurb
import homesafe.shared.generated.resources.fitness_figure_true_3d_label
import kotlinx.coroutines.flow.Flow
import org.jetbrains.compose.resources.StringResource

/**
 * How the figure that performs an exercise is drawn. All three show the same movement
 * ([MovementKind]) and the same muscles at work; the finish changes.
 */
enum class FigureStyle(val label: StringResource, val blurb: StringResource) {
    /** A modelled lifter rendered ahead of time, a rep as a sheet of frames played back, the working muscles laid over it as light. */
    TRUE_3D(Res.string.fitness_figure_true_3d_label, Res.string.fitness_figure_true_3d_blurb),

    /** Pale marble with veins that follow the skin. */
    STONE(Res.string.fitness_figure_stone_label, Res.string.fitness_figure_stone_blurb),

    /** An anatomy study in dark iron with gauges for each muscle’s role. */
    FORGED(Res.string.fitness_figure_forged_label, Res.string.fitness_figure_forged_blurb),
    ;

    companion object {
        val DEFAULT = TRUE_3D

        /** A stored name this build doesn't know (a downgrade after a newer one added a style) falls back to the default. */
        fun fromName(name: String?): FigureStyle = entries.firstOrNull { it.name == name } ?: DEFAULT
    }
}

enum class FigureModel(val label: StringResource) {
    MALE(Res.string.fitness_figure_male),
    FEMALE(Res.string.fitness_figure_female),
    ;

    companion object {
        val DEFAULT = MALE

        fun fromName(name: String?): FigureModel = entries.firstOrNull { it.name == name } ?: DEFAULT
    }
}

enum class RunMetric { TIME, DISTANCE, PACE, HEART, AVERAGE }

enum class WorkoutMetric { VOLUME, REPS }

data class DashboardPreferences(val run: RunMetric = RunMetric.TIME, val workout: WorkoutMetric = WorkoutMetric.VOLUME)

data class FigurePreferences(val style: FigureStyle, val model: FigureModel)

/** The fitness app's own preferences, kept on the device. They are this install's, and no part of the training log or a copy of it. */
interface FitnessPreferencesRepository {
    fun observeDashboard(): Flow<DashboardPreferences>

    suspend fun setDashboard(run: RunMetric? = null, workout: WorkoutMetric? = null)

    fun observeFigures(): Flow<FigurePreferences>

    suspend fun setFigureModel(model: FigureModel)

    suspend fun setFigureStyle(style: FigureStyle)
}
