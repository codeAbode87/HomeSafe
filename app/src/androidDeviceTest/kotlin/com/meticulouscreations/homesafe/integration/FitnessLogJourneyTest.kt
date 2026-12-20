package com.meticulouscreations.homesafe.integration

import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import com.meticulouscreations.homesafe.ui.screens.InnerApp
import com.meticulouscreations.homesafe.ui.screens.drawerQuickAppTestTag
import kotlin.test.Test

@Suppress("TooManyFunctions") // a test per behaviour
class FitnessLogJourneyTest {

    private fun AppJourney.bench() {
        fitness()
        tapTag("fitness_tab_lifts")
        tapTag("fitness_add_exercise")
        replaceField("fitness_add_exercise_name", "Bench press")
        pressTag("fitness_add_exercise_confirm")
        awaitTag("fitness_lift_chest/bench-press")
    }

    private fun AppJourney.editor() {
        bench()
        tapTag("fitness_lift_chest/bench-press")
        tapTag("fitness_exercise_edit")
    }

    private fun AppJourney.workout() {
        bench()
        tapTag("fitness_tab_today")
        pressTag("fitness_day_chest")
        awaitTag("fitness_workout")
    }

    @Test
    fun addingTheFirstLiftReplacesTheTodayInvitation() = runAppJourney {
        bench()
        tapTag("fitness_tab_today")
        awaitTag("fitness_day_chest")
        awaitGone(hasTestTag("fitness_today_empty"))
    }

    @Test
    fun newLiftSurvivesClosingAndReopeningFitness() = runAppJourney {
        bench()
        tapTag("fitness_back")
        signIn.awaitForm()
        tapTag(drawerQuickAppTestTag(InnerApp.FITNESS))
        tapTag("fitness_tab_lifts")
        awaitTag("fitness_lift_chest/bench-press")
    }

    @Test
    fun discardingAnEditLeavesTheOriginalName() = runAppJourney {
        editor()
        replaceField("fitness_edit_name", "Incline press")
        tapTag("fitness_back")
        awaitTag("fitness_exercise")
        awaitText("Bench press")
        awaitGone(hasText("Incline press"))
    }

    @Test
    fun savingAnEditRenamesTheLiftOnItsShelf() = runAppJourney {
        editor()
        replaceField("fitness_edit_name", "Incline press")
        pressTag("fitness_edit_save")
        awaitTag("fitness_exercise")
        tapTag("fitness_back")
        awaitTag("fitness_lifts")
        awaitText("Incline press")
        awaitGone(hasText("Bench press"))
    }

    @Test
    fun deletingTheOnlyLiftRequiresConfirmationAndEmptiesToday() = runAppJourney {
        editor()
        pressTag("fitness_edit_delete")
        awaitText("Tap again to delete for good")
        pressTag("fitness_edit_delete")
        awaitTag("fitness_lifts")
        awaitGone(hasTestTag("fitness_lift_chest/bench-press"))
        tapTag("fitness_tab_today")
        awaitTag("fitness_today_empty")
    }

    @Test
    fun switchingShelvesFiltersTheNewLift() = runAppJourney {
        bench()
        tapTag("fitness_lifts_legs")
        awaitGone(hasTestTag("fitness_lift_chest/bench-press"))
        tapTag("fitness_lifts_chest")
        awaitTag("fitness_lift_chest/bench-press")
    }

    @Test
    fun aStartedWorkoutCanBeResumedFromToday() = runAppJourney {
        workout()
        tapTag("fitness_back")
        pressTag("fitness_today_resume")
        awaitTag("fitness_workout")
        awaitText("Bench press")
    }

    @Test
    fun cancellingAnEmptyWorkoutLeavesNoHistory() = runAppJourney {
        workout()
        pressTag("fitness_workout_finish")
        awaitTag("fitness_today")
        awaitGone(hasTestTag("fitness_today_resume"))
        tapTag("fitness_tab_history")
        awaitTag("fitness_history_empty")
    }

    @Test
    fun loggingASetStartsRestAndAllowsEarlyFinish() = runAppJourney {
        workout()
        tapTag("fitness_exercise_row_chest/bench-press")
        pressTag("fitness_logger_log")
        awaitTag("fitness_rest")
        tapTag("fitness_rest_skip")
        awaitGone(hasTestTag("fitness_rest"))
        revealInList(hasTestTag("fitness_workout"), "cancel", hasTestTag("fitness_workout_cancel"))
    }

    @Test
    fun loggedWorkoutCanBeFinishedAndFoundInHistory() = runAppJourney {
        workout()
        tapTag("fitness_exercise_row_chest/bench-press")
        pressTag("fitness_logger_log")
        pressTag("fitness_rest_skip")
        revealInList(hasTestTag("fitness_workout"), "finish", hasTestTag("fitness_workout_finish"))
        pressTag("fitness_workout_finish")
        awaitTag("fitness_today")
        tapTag("fitness_tab_history")
        awaitTag("fitness_history_month_stats")
        awaitGone(hasTestTag("fitness_history_empty"))
    }

    @Test
    fun editingFromAWorkoutReturnsToTheSameWorkout() = runAppJourney {
        workout()
        tapTag("fitness_exercise_row_chest/bench-press")
        pressTag("fitness_exercise_edit_chest/bench-press")
        replaceField("fitness_edit_name", "Pause press")
        pressTag("fitness_edit_save")
        awaitTag("fitness_workout")
        awaitText("Pause press")
    }

    @Test
    fun liftDetailsFromAWorkoutPopBackToTheSameExercise() = runAppJourney {
        workout()
        tapTag("fitness_exercise_row_chest/bench-press")
        pressCopy("Ladder and history")
        awaitTag("fitness_exercise")
        tapTag("fitness_back")
        awaitTag("fitness_workout")
        awaitTag("fitness_exercise_row_chest/bench-press")
    }

    @Test
    fun finishedWorkoutIsStillInHistoryAfterReopeningTheDiary() = runAppJourney {
        workout()
        tapTag("fitness_exercise_row_chest/bench-press")
        pressTag("fitness_logger_log")
        pressTag("fitness_rest_skip")
        revealInList(hasTestTag("fitness_workout"), "finish", hasTestTag("fitness_workout_finish"))
        pressTag("fitness_workout_finish")
        awaitTag("fitness_today")
        tapTag("fitness_back")
        signIn.awaitForm()
        tapTag(drawerQuickAppTestTag(InnerApp.FITNESS))
        awaitTag("fitness_today")
        awaitGone(hasTestTag("fitness_today_resume"))
        tapTag("fitness_tab_history")
        awaitTag("fitness_history_month_stats")
        awaitGone(hasTestTag("fitness_history_empty"))
    }
}
