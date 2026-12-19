package com.meticulouscreations.homesafe.integration

import androidx.compose.ui.test.hasTestTag
import kotlin.test.Test

/** The desktop has no run recorder or heart sensor, so its diary omits these controls. */
class FitnessDeviceJourneyTest {

    @Test
    fun todayOpensTheEmptyRunLog() = runAppJourney {
        fitness()
        pressTag("fitness_runs_door")
        awaitTag("fitness_runs_empty")
        awaitTag("fitness_run_start")
        tapTag("fitness_back")
        awaitTag("fitness_today_empty")
    }

    @Test
    fun progressHeartSettingsReturnToProgress() = runAppJourney {
        fitness()
        tapTag("fitness_tab_progress")
        pressTag("fitness_progress_heart")
        awaitTag("fitness_heart_zones_card")
        tapTag("fitness_back")
        awaitTag("fitness_progress")
    }

    @Test
    fun savingAMaximumKeepsThatModeWhenReopened() = runAppJourney {
        fitness()
        tapTag("fitness_heart_pill")
        pressTag("fitness_heart_mode_max")
        awaitTag("fitness_heart_max")
        pressTag("fitness_heart_save")
        tapTag("fitness_back")
        tapTag("fitness_heart_pill")
        awaitTag("fitness_heart_max")
        awaitGone(hasTestTag("fitness_heart_age"))
    }
}
