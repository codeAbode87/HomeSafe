package com.meticulouscreations.homesafe.fitness.data

import com.meticulouscreations.homesafe.data.FitnessDao
import com.meticulouscreations.homesafe.fitness.domain.DashboardPreferences
import com.meticulouscreations.homesafe.fitness.domain.FigureModel
import com.meticulouscreations.homesafe.fitness.domain.FigurePreferences
import com.meticulouscreations.homesafe.fitness.domain.FigureStyle
import com.meticulouscreations.homesafe.fitness.domain.FitnessPreferencesRepository
import com.meticulouscreations.homesafe.fitness.domain.RunMetric
import com.meticulouscreations.homesafe.fitness.domain.WorkoutMetric
import dev.zacsweers.metro.AppScope
import dev.zacsweers.metro.ContributesBinding
import dev.zacsweers.metro.Inject
import dev.zacsweers.metro.SingleIn
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map

/** The fitness app's preferences in the app's database: one row of [FitnessDao]'s, apart from the training log. */
@Inject
@SingleIn(AppScope::class)
@ContributesBinding(AppScope::class)
class FitnessPreferencesRepositoryImpl(private val dao: FitnessDao) : FitnessPreferencesRepository {

    override fun observeDashboard(): Flow<DashboardPreferences> = dao.observePreferences().map { row ->
        DashboardPreferences(
            RunMetric.entries.firstOrNull { it.name == row?.runMetric } ?: RunMetric.TIME,
            WorkoutMetric.entries.firstOrNull { it.name == row?.workoutMetric } ?: WorkoutMetric.VOLUME,
        )
    }.distinctUntilChanged()

    override suspend fun setDashboard(run: RunMetric?, workout: WorkoutMetric?) {
        dao.updateFigure(runMetric = run?.name, workoutMetric = workout?.name, defaultStyle = FigureStyle.DEFAULT.name)
    }

    override fun observeFigures(): Flow<FigurePreferences> = dao.observePreferences().map {
        FigurePreferences(FigureStyle.fromName(it?.figureStyle), FigureModel.fromName(it?.figureModel))
    }.distinctUntilChanged()

    override suspend fun setFigureModel(model: FigureModel) {
        dao.updateFigure(model = model.name, defaultStyle = FigureStyle.DEFAULT.name)
    }

    override suspend fun setFigureStyle(style: FigureStyle) {
        dao.updateFigure(style = style.name, defaultStyle = FigureStyle.DEFAULT.name)
    }
}
