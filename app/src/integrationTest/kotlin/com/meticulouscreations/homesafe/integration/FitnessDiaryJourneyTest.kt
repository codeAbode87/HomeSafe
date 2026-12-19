package com.meticulouscreations.homesafe.integration

import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.isNotEnabled
import kotlin.test.Test

class FitnessDiaryJourneyTest {

    private fun AppJourney.notes() {
        fitness()
        tapTag("fitness_today_import")
        replaceField("fitness_import_text", NOTE)
    }

    private fun AppJourney.importNotes() {
        notes()
        pressTag("fitness_import_confirm")
        pressTag("fitness_import_done_button")
        awaitTag("fitness_today")
    }

    private companion object {
        const val NOTE = "Hack squat\n- 90lbs - 12 reps\n- 120lbs - 10 reps"
    }

    @Test
    fun manualEntryInvitationLeadsToTheLiftShelf() = runAppJourney {
        fitness()
        pressCopy("Add an exercise by hand")
        awaitTag("fitness_add_exercise")
        awaitTag("fitness_lifts")
    }

    @Test
    fun changingTabsDropsAnUnconfirmedExercise() = runAppJourney {
        fitness()
        tapTag("fitness_tab_lifts")
        tapTag("fitness_add_exercise")
        replaceField("fitness_add_exercise_name", "Curl")
        tapTag("fitness_tab_today")
        tapTag("fitness_tab_lifts")
        awaitGone(hasTestTag("fitness_add_exercise_name"))
        tapTag("fitness_tab_today")
        awaitTag("fitness_today_empty")
    }

    @Test
    fun unreadableNotesCannotBeImported() = runAppJourney {
        fitness()
        tapTag("fitness_today_import")
        replaceField("fitness_import_text", "123")
        awaitText("Nothing here reads as an exercise yet.")
        awaitGone(hasTestTag("fitness_import_confirm"))
    }

    @Test
    fun previewingThenLeavingDoesNotCreateExercises() = runAppJourney {
        notes()
        awaitTag("fitness_import_preview")
        tapTag("fitness_back")
        awaitTag("fitness_today_empty")
    }

    @Test
    fun importingNotesPopulatesTheLiftShelf() = runAppJourney {
        importNotes()
        tapTag("fitness_tab_lifts")
        awaitTag("fitness_lift_legs/hack-squat")
    }

    @Test
    fun reimportingTheSameNoteIdentifiesExistingSets() = runAppJourney {
        importNotes()
        tapTag("fitness_tab_lifts")
        pressTag("fitness_lifts_import")
        replaceField("fitness_import_text", NOTE)
        awaitText("Everything here is already in your log.")
        awaitGone(hasTestTag("fitness_import_confirm"))
    }

    @Test
    fun emptyHistoryCannotNavigateOutsideTheLog() = runAppJourney {
        fitness()
        tapTag("fitness_tab_history")
        awaitTag("fitness_history_empty")
        awaitNode(hasTestTag("fitness_history_previous") and isNotEnabled())
        awaitNode(hasTestTag("fitness_history_next") and isNotEnabled())
    }

    @Test
    fun choosingAPhaseRequiresConfirmationAndUpdatesToday() = runAppJourney {
        fitness()
        tapTag("fitness_tab_progress")
        pressTag("fitness_phase_cut")
        pressTag("fitness_phase_confirm")
        tapTag("fitness_tab_today")
        awaitText("Cut · day 1", substring = true)
    }
}
