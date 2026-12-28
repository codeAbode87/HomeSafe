package com.meticulouscreations.homesafe.fitness.data

import com.meticulouscreations.homesafe.data.FitnessPreferencesEntity
import com.meticulouscreations.homesafe.data.InMemoryFitnessDao
import com.meticulouscreations.homesafe.fitness.FitnessTestData.exercise
import com.meticulouscreations.homesafe.fitness.domain.DashboardPreferences
import com.meticulouscreations.homesafe.fitness.domain.FigureModel
import com.meticulouscreations.homesafe.fitness.domain.FigureStyle
import com.meticulouscreations.homesafe.fitness.domain.RunMetric
import com.meticulouscreations.homesafe.fitness.domain.SetDraft
import com.meticulouscreations.homesafe.fitness.domain.WorkoutMetric
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.test.runTest
import kotlin.test.Test
import kotlin.test.assertEquals

class FitnessPreferencesRepositoryImplTest {

    @Test
    fun withNothingSavedTheFigureIsTheRenderedOne() = runTest {
        assertEquals(FigureStyle.TRUE_3D, FitnessPreferencesRepositoryImpl(InMemoryFitnessDao()).observeFigures().first().style)
    }

    @Test
    fun modelAndStyleAreSavedIndependently() = runTest {
        val dao = InMemoryFitnessDao()
        val prefs = FitnessPreferencesRepositoryImpl(dao)
        assertEquals(FigureModel.DEFAULT, prefs.observeFigures().first().model)
        dao.upsertPreferences(FitnessPreferencesEntity(figureStyle = "STONE", figureModel = "UNKNOWN"))
        assertEquals(FigureModel.DEFAULT, prefs.observeFigures().first().model)
        prefs.setFigureModel(FigureModel.FEMALE)
        assertEquals(FigureStyle.STONE, prefs.observeFigures().first().style)
        prefs.setFigureStyle(FigureStyle.FORGED)
        assertEquals(FigureModel.FEMALE, FitnessPreferencesRepositoryImpl(dao).observeFigures().first().model)
        prefs.setFigureModel(FigureModel.MALE)
        assertEquals(FigureStyle.FORGED, prefs.observeFigures().first().style)
    }

    @Test
    fun bothDashboardChoicesSurviveModelChangesAndReopening() = runTest {
        val dao = InMemoryFitnessDao()
        val prefs = FitnessPreferencesRepositoryImpl(dao)
        assertEquals(DashboardPreferences(), prefs.observeDashboard().first())
        prefs.setDashboard(run = RunMetric.HEART)
        prefs.setFigureModel(FigureModel.FEMALE)
        prefs.setDashboard(workout = WorkoutMetric.REPS)
        prefs.setFigureStyle(FigureStyle.STONE)
        val reopened = FitnessPreferencesRepositoryImpl(dao)
        assertEquals(DashboardPreferences(RunMetric.HEART, WorkoutMetric.REPS), reopened.observeDashboard().first())
        assertEquals(FigureModel.FEMALE, reopened.observeFigures().first().model)
    }

    @Test
    fun aChosenFigureIsReadBackByWhoeverAsksNext() = runTest {
        val dao = InMemoryFitnessDao()
        FitnessPreferencesRepositoryImpl(dao).setFigureStyle(FigureStyle.STONE)

        assertEquals(FigureStyle.STONE, FitnessPreferencesRepositoryImpl(dao).observeFigures().first().style)

        FitnessPreferencesRepositoryImpl(dao).setFigureStyle(FigureStyle.FORGED)
        assertEquals(FigureStyle.FORGED, FitnessPreferencesRepositoryImpl(dao).observeFigures().first().style)
    }

    @Test
    fun aStyleThisBuildDoesNotKnowFallsBackToTheDefault() = runTest {
        val dao = InMemoryFitnessDao()
        dao.upsertPreferences(FitnessPreferencesEntity(figureStyle = "HOLOGRAM"))

        assertEquals(FigureStyle.DEFAULT, FitnessPreferencesRepositoryImpl(dao).observeFigures().first().style)
    }

    @Test
    fun theChoiceIsNoPartOfTheTrainingLogOrOfACopyOfIt() = runTest {
        val dao = InMemoryFitnessDao()
        val log = FitnessRepositoryImpl(dao)
        FitnessPreferencesRepositoryImpl(dao).setFigureStyle(FigureStyle.STONE)
        val bench = exercise()
        log.saveExercises(listOf(bench))
        log.addSets(listOf(SetDraft(bench.id, 135.0, 8, 1_000)))

        // A copy brought in to an install that had chosen nothing leaves that install's figure as it was.
        val other = InMemoryFitnessDao()
        FitnessRepositoryImpl(other).bringIn(log.logCopy())

        assertEquals(1, FitnessRepositoryImpl(other).sets.first().size)
        assertEquals(FigureStyle.DEFAULT, FitnessPreferencesRepositoryImpl(other).observeFigures().first().style)
        assertEquals(FigureStyle.STONE, FitnessPreferencesRepositoryImpl(dao).observeFigures().first().style)
    }
}
