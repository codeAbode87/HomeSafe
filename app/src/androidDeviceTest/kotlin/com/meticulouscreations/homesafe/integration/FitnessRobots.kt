package com.meticulouscreations.homesafe.integration

import com.meticulouscreations.homesafe.data.FitnessHeartSettingsEntity
import com.meticulouscreations.homesafe.data.FitnessLogRows
import com.meticulouscreations.homesafe.data.createFitnessDao
import com.meticulouscreations.homesafe.fitness.live.LiveWorkouts
import com.meticulouscreations.homesafe.ui.screens.InnerApp
import com.meticulouscreations.homesafe.ui.screens.drawerQuickAppTestTag
import kotlinx.coroutines.runBlocking

// Room outlives the app graph. Start each diary in the test database with an empty log.
private fun AppJourney.resetTrainingLog() = runBlocking {
    LiveWorkouts.process.skipRest()
    LiveWorkouts.process.show(null)
    createFitnessDao(graph.platformContext).replaceLog(
        FitnessLogRows(),
        FitnessHeartSettingsEntity(maxBpm = null, age = null, restingBpm = null, sensorAddress = null, sensorName = null),
    )
}

internal fun AppJourney.fitness() {
    resetTrainingLog()
    signIn.awaitForm()
    tapTag(drawerQuickAppTestTag(InnerApp.FITNESS))
    awaitTag("fitness_today_empty")
}
