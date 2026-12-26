package com.meticulouscreations.homesafe.uitest

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.ClipboardManager
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.ComposeUiTest
import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.SemanticsNodeInteraction
import androidx.compose.ui.test.assert
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotSelected
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.assertTextEquals
import androidx.compose.ui.test.hasAnyAncestor
import androidx.compose.ui.test.hasAnyDescendant
import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performScrollToKey
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.test.v2.runComposeUiTest
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.unit.dp
import com.meticulouscreations.homesafe.fitness.FitnessUiState
import com.meticulouscreations.homesafe.fitness.HeartUiState
import com.meticulouscreations.homesafe.fitness.ImportState
import com.meticulouscreations.homesafe.fitness.WorkoutSession
import com.meticulouscreations.homesafe.fitness.domain.BodyPart
import com.meticulouscreations.homesafe.fitness.domain.Exercise
import com.meticulouscreations.homesafe.fitness.domain.FigureStyle
import com.meticulouscreations.homesafe.fitness.domain.HeartProfile
import com.meticulouscreations.homesafe.fitness.domain.HeartSensor
import com.meticulouscreations.homesafe.fitness.domain.HeartSensorState
import com.meticulouscreations.homesafe.fitness.domain.LogMerge
import com.meticulouscreations.homesafe.fitness.domain.Muscle
import com.meticulouscreations.homesafe.fitness.domain.PhaseKind
import com.meticulouscreations.homesafe.fitness.domain.WorkoutFocus
import com.meticulouscreations.homesafe.fitness.ui.FitnessActions
import com.meticulouscreations.homesafe.fitness.ui.FitnessAppContent
import com.meticulouscreations.homesafe.fitness.ui.FitnessFixtures
import com.meticulouscreations.homesafe.fitness.ui.FitnessPage
import com.meticulouscreations.homesafe.fitness.ui.FitnessTab
import com.meticulouscreations.homesafe.fitness.ui.LocalFitnessShaders
import com.meticulouscreations.homesafe.ui.preview.FrigatePreview
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.time.Duration.Companion.minutes

/**
 * The fitness app's screens, drawn from the made-up training log and driven through their test
 * tags: the tabs, the pages pushed over them, the set logger, and the way each reports a choice
 * back through [FitnessActions]. The shaders are off but for one test: the JVM draws them in
 * software, seconds a frame, and what these tests check is the same over the plain gradients.
 *
 * Every test sets `mainClock.autoAdvance = false` and steps the clock itself, as the other screen
 * tests do: the app has animations that never end, and an auto-advancing clock would wait on them.
 * A tap goes by its click action rather than a touch, so it doesn't matter whether the control is
 * inside the small window the tests use.
 */
@OptIn(ExperimentalTestApi::class)
class FitnessAppUiTest {

    private val hackSquat = FitnessFixtures.exercise("Hack squat")

    /** What the screens asked of the app. */
    private class Calls {
        var closed = 0
        var finished = 0
        var cancelled = 0
        var importConfirmed = 0
        var importCleared = 0
        var copiesSent = 0

        /** Whether there is a share sheet to send a copy of the log through, as there is on Android. */
        var canSendCopy = false
        var restSkipped = 0
        var flashDismissed = 0
        var heartConnects = 0
        var heartForgotten = 0
        var heartSearchStops = 0
        var noticesDismissed = 0
        val chosenSensors = mutableListOf<HeartSensor>()
        val heartProfiles = mutableListOf<HeartProfile>()
        val started = mutableListOf<WorkoutFocus>()
        val logged = mutableListOf<Triple<String, Double, Int>>()
        val phases = mutableListOf<PhaseKind>()
        val weighed = mutableListOf<Double>()
        val added = mutableListOf<Pair<String, BodyPart>>()
        val importTexts = mutableListOf<String>()
        val deletedExercises = mutableListOf<String>()
        val saved = mutableListOf<Exercise>()
        val figureStyles = mutableListOf<FigureStyle>()
        val deletedSessions = mutableListOf<WorkoutSession>()

        fun actions() = FitnessActions(
            onClose = { closed++ },
            onStartWorkout = { started += it },
            onFinishWorkout = { finished++ },
            onCancelWorkout = { cancelled++ },
            onDeleteSession = { deletedSessions += it },
            onLogSet = { id, weight, reps -> logged += Triple(id, weight, reps) },
            onSkipRest = { restSkipped++ },
            onDismissFlash = { flashDismissed++ },
            onAddExercise = { name, part -> added += name to part },
            onSaveExercise = { saved += it },
            onDeleteExercise = { deletedExercises += it },
            onStartPhase = { phases += it },
            onLogBodyweight = { weighed += it },
            onImportText = { importTexts += it },
            onConfirmImport = { importConfirmed++ },
            onClearImport = { importCleared++ },
            onSendCopy = if (canSendCopy) ({ copiesSent++ }) else null,
            onConnectHeart = { heartConnects++ },
            onChooseHeartSensor = { chosenSensors += it },
            onForgetHeartSensor = { heartForgotten++ },
            onStopHeartSearch = { heartSearchStops++ },
            onSaveHeartProfile = { heartProfiles += it },
            onDismissZoneNotice = { noticesDismissed++ },
            onFigureStyle = { figureStyles += it },
        )
    }

    /**
     * The app on a small phone, whatever the test window is; [tall] makes it a very long one, for
     * a test that needs the foot of a lazy list composed.
     */
    private fun ComposeUiTest.show(
        state: FitnessUiState,
        calls: Calls,
        tab: FitnessTab = FitnessTab.TODAY,
        page: FitnessPage? = null,
        shaders: Boolean = false,
        tall: Boolean = false,
        heart: HeartUiState = HeartUiState(),
    ) {
        mainClock.autoAdvance = false
        setContent {
            FrigatePreview {
                CompositionLocalProvider(LocalFitnessShaders provides shaders) {
                    Box(Modifier.fillMaxSize()) {
                        Box(Modifier.requiredSize(360.dp, if (tall) 2_400.dp else 720.dp)) {
                            FitnessAppContent(state, calls.actions(), initialTab = tab, initialPage = page, heart = heart)
                        }
                    }
                }
            }
        }
        settle()
    }

    /** Past the page transitions and the nav sliding in or out. */
    private fun ComposeUiTest.settle() = mainClock.advanceTimeBy(1_000, ignoreFrameDuration = true)

    private fun ComposeUiTest.tap(tag: String) {
        onNodeWithTag(tag).tap()
        settle()
    }

    private fun SemanticsNodeInteraction.tap() = performSemanticsAction(SemanticsActions.OnClick)

    /** The node says [text], itself or in something inside it: a tappable row speaks for its children, a plain one doesn't. */
    private fun says(text: String) = hasText(text) or hasAnyDescendant(hasText(text))

    private fun ComposeUiTest.assertShown(tag: String) {
        onNodeWithTag(tag).assertExists()
    }

    private fun ComposeUiTest.assertNotShown(tag: String) {
        assertEquals(0, onAllNodesWithTag(tag).fetchSemanticsNodes(atLeastOneRootRequired = false).size)
    }

    // ---- Today --------------------------------------------------------------------------------

    @Test
    fun todayDrawsThroughItsShadersAndOffersTheThreeDays() = runComposeUiTest(testTimeout = 5.minutes) {
        // The one test here drawn through the real shaders: they compile, take their uniforms and draw.
        show(FitnessFixtures.state(), Calls(), shaders = true)
        assertShown("fitness_app")
        assertShown("fitness_today")
        assertShown("fitness_day_legs")
        assertShown("fitness_day_chest")
        assertShown("fitness_day_back")
    }

    @Test
    fun aDayStartsItsWorkout() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state(), calls)
        tap("fitness_day_legs")
        assertEquals(listOf(WorkoutFocus.LEGS), calls.started)
    }

    @Test
    fun withNothingLoggedTodayInvitesTheNotesIn() = runComposeUiTest(testTimeout = 5.minutes) {
        show(FitnessFixtures.empty, Calls())
        assertShown("fitness_today_empty")
        assertNotShown("fitness_day_legs")
        tap("fitness_today_import")
        assertShown("fitness_import")
    }

    @Test
    fun closeLeavesTheAppFromATabAndOnlyPopsFromAPage() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state(), calls, page = FitnessPage.Import)
        assertShown("fitness_import")
        tap("fitness_back")
        assertEquals(0, calls.closed)
        assertShown("fitness_today")
        tap("fitness_back")
        assertEquals(1, calls.closed)
    }

    // ---- A workout ----------------------------------------------------------------------------

    @Test
    fun aWorkoutInProgressIsResumedFromToday() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state(working = true), calls)
        assertNotShown("fitness_day_legs")
        tap("fitness_today_resume")
        assertShown("fitness_workout")
        assertEquals(emptyList(), calls.started)
    }

    @Test
    fun theLoggerOpensOnTheTargetAndLogsItInOneTap() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        val state = FitnessFixtures.state(working = true)
        show(state, calls, page = FitnessPage.Workout)
        // Resting from the hack squat, so it is the one that is open.
        assertShown("fitness_logger")
        tap("fitness_logger_log")
        val last = state.workout!!.entry(hackSquat.id)!!.sets.last()
        assertEquals(listOf(Triple(hackSquat.id, last.weight, last.reps)), calls.logged)
    }

    @Test
    fun completingAnExerciseClosesItsLoggerAndCanBeUndone() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state(working = true), calls, page = FitnessPage.Workout, tall = true)
        tap("fitness_exercise_done")
        assertNotShown("fitness_logger")
        onNodeWithTag("fitness_completed").assert(says("1"))
        tap("fitness_exercise_row_${hackSquat.id}")
        tap("fitness_exercise_done")
        onNodeWithTag("fitness_completed").assert(says("0"))
        assertEquals(emptyList(), calls.logged)
    }

    @Test
    fun aSupersetSwitchesBothWaysAndCanBeUnpaired() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state(working = true), calls, page = FitnessPage.Workout, tall = true)
        val calf = FitnessFixtures.exercise("Calf machine")
        tap("fitness_pair")
        tap("fitness_browse_calves")
        tap("fitness_add_match_${calf.id}")
        assertShown("fitness_unpair")
        tap("fitness_logger_log")
        assertShown("fitness_rest")
        tap("fitness_logger_log")
        assertEquals(listOf(hackSquat.id, calf.id), calls.logged.map { it.first })
        tap("fitness_unpair")
        tap("fitness_logger_log")
        assertEquals(hackSquat.id, calls.logged.last().first)
    }

    @Test
    fun theSteppersChangeWhatIsLogged() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        val state = FitnessFixtures.state(working = true)
        show(state, calls, page = FitnessPage.Workout)
        val last = state.workout!!.entry(hackSquat.id)!!.sets.last()
        onNode(hasContentDescription("One rep more") and hasAnyAncestor(hasTestTag("fitness_logger"))).tap()
        onNode(hasContentDescription("More weight") and hasAnyAncestor(hasTestTag("fitness_logger"))).tap()
        settle()
        tap("fitness_logger_log")
        assertEquals(listOf(Triple(hackSquat.id, last.weight + hackSquat.increment, last.reps + 1)), calls.logged)
    }

    @Test
    fun anExerciseOpensInPlaceAndTheRestCanBeSkipped() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state(working = true), calls, page = FitnessPage.Workout)
        assertShown("fitness_rest")
        tap("fitness_rest_skip")
        assertEquals(1, calls.restSkipped)
        // Shutting the open exercise takes its logger away; opening another brings one back.
        tap("fitness_exercise_row_${hackSquat.id}")
        assertNotShown("fitness_logger")
        tap("fitness_exercise_row_${FitnessFixtures.exercise("Leg curl").id}")
        assertShown("fitness_logger")
    }

    @Test
    fun calvesAddedToABackDayAreStillThereAfterVisitingTheirOwnPage() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        val calves = FitnessFixtures.exercise("Calf machine")
        show(FitnessFixtures.state(working = true, resting = false, backDay = true), calls, page = FitnessPage.Workout, tall = true)
        assertNotShown("fitness_exercise_${calves.id}")
        tap("fitness_regular_${calves.id}")
        // Added under its own shelf, open for its first set, and no longer offered.
        assertShown("fitness_exercise_${calves.id}")
        assertShown("fitness_logger")
        assertNotShown("fitness_regular_${calves.id}")
        tap("fitness_exercise_edit_${calves.id}")
        tap("fitness_back")
        assertShown("fitness_exercise_${calves.id}")
    }

    @Test
    fun chestDayOffersCoreAndCalvesAndCanBrowseBackWithoutChangingFocus() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        val state = FitnessFixtures.chestDay()
        val crunch = state.boards.single { it.exercise.primary == Muscle.ABS }.exercise
        val calf = FitnessFixtures.exercise("Calf machine")
        val row = FitnessFixtures.exercise("High row")
        show(state, calls, page = FitnessPage.Workout, tall = true)
        assertShown("fitness_regular_${calf.id}")
        tap("fitness_regular_${crunch.id}")
        assertShown("fitness_exercise_${crunch.id}")
        assertNotShown("fitness_regular_${crunch.id}")
        tap("fitness_add_exercise")
        tap("fitness_browse_calves")
        assertShown("fitness_add_match_${calf.id}")
        assertNotShown("fitness_add_match_${row.id}")
        tap("fitness_browse_back")
        tap("fitness_add_match_${row.id}")
        assertShown("fitness_exercise_${row.id}")
        assertShown("fitness_exercise_${crunch.id}")
        assertShown("fitness_exercise_${FitnessFixtures.exercise("Chest fly machine").id}")
        assertEquals(emptyList(), calls.added)
        assertEquals(emptyList(), calls.started)
    }

    @Test
    fun aNewCalfExerciseOnChestDayDefaultsToLegs() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.chestDay(), calls, page = FitnessPage.Workout, tall = true)
        tap("fitness_add_exercise")
        onNodeWithTag("fitness_add_exercise_name").performTextInput("Standing calf raises")
        settle()
        tap("fitness_add_exercise_confirm")
        assertEquals(listOf("Standing calf raises" to BodyPart.LEGS), calls.added)
    }

    @Test
    fun anExerciseFromAnotherShelfIsFoundByNameAndAdded() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        val curl = FitnessFixtures.exercise("Leg curl")
        show(FitnessFixtures.state(working = true, resting = false, backDay = true), calls, page = FitnessPage.Workout, tall = true)
        tap("fitness_add_exercise")
        onNodeWithTag("fitness_add_exercise_name").performTextInput("curl leg")
        settle()
        tap("fitness_add_match_${curl.id}")
        assertShown("fitness_exercise_${curl.id}")
        // Found, not made again.
        assertEquals(emptyList(), calls.added)
    }

    @Test
    fun finishingAWorkoutSaysSoAndLeavesItsPage() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state(working = true), calls, page = FitnessPage.Workout, tall = true)
        tap("fitness_workout_finish")
        assertEquals(1, calls.finished)
        assertNotShown("fitness_workout")
    }

    @Test
    fun cancellingAWorkoutWithSetsInItTakesASecondTapAndLeavesItsPage() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state(working = true), calls, page = FitnessPage.Workout, tall = true)
        // The first tap only asks, saying what would go.
        tap("fitness_workout_cancel")
        assertEquals(0, calls.cancelled)
        onNodeWithTag("fitness_workout_cancel").assert(says("Tap again to discard all 3 sets"))
        tap("fitness_workout_cancel")
        assertEquals(1, calls.cancelled)
        assertEquals(0, calls.finished)
        assertNotShown("fitness_workout")
    }

    @Test
    fun aWorkoutWithNothingLoggedHasOnlyTheOneButtonToCloseIt() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        val working = FitnessFixtures.state(working = true, resting = false)
        val empty = working.copy(workout = working.workout?.copy(entries = emptyList()))
        show(empty, calls, page = FitnessPage.Workout, tall = true)
        assertNotShown("fitness_workout_cancel")
        // Closed through the log, which keeps it after all if a set was on its way in.
        tap("fitness_workout_finish")
        assertEquals(1, calls.finished)
        assertEquals(0, calls.cancelled)
    }

    // ---- History ------------------------------------------------------------------------------

    private val lastBack = FitnessFixtures.state().history.first { it.focus == WorkoutFocus.BACK }

    @Test
    fun historyShowsTheMonthItIsWithItsWorkoutsAndWhatTheyCameTo() = runComposeUiTest(testTimeout = 5.minutes) {
        show(FitnessFixtures.state(), Calls(), tab = FitnessTab.HISTORY, tall = true)
        assertShown("fitness_history")
        onNodeWithTag("fitness_history_month").assertTextEquals("October 2026")
        // Legs on the 2nd, chest on the 4th, back on the 6th; the 8th is today.
        onNodeWithTag("fitness_history_day_6").assert(hasContentDescription("October 6, 1 session logged"))
        onNodeWithTag("fitness_history_day_7").assert(hasContentDescription("October 7, nothing logged"))
        // The ring round today is said in words.
        onNodeWithTag("fitness_history_day_8").assert(hasContentDescription("Today, October 8, nothing logged"))
        onNodeWithTag("fitness_history_month_stats").assert(says("3"))
        onNodeWithTag("fitness_history_month_stats").assert(says("22"))
        assertShown("fitness_session_${lastBack.workout?.id}")
        onNodeWithTag("fitness_session_${lastBack.workout?.id}").assert(says("6 sets · 3 exercises · 7,722 lb"))
        onNodeWithTag("fitness_session_${lastBack.workout?.id}").assert(says("55 min"))
    }

    @Test
    fun aDayOfTheMonthNarrowsTheListToItAndTheWholeMonthComesBack() = runComposeUiTest(testTimeout = 5.minutes) {
        val state = FitnessFixtures.state()
        val inOctober = state.history.filter { it.epochDay >= lastBack.epochDay - 5 }
        show(state, Calls(), tab = FitnessTab.HISTORY, tall = true)
        inOctober.forEach { assertShown("fitness_session_${it.workout?.id}") }
        tap("fitness_history_day_6")
        assertShown("fitness_session_${lastBack.workout?.id}")
        inOctober.filter { it != lastBack }.forEach { assertNotShown("fitness_session_${it.workout?.id}") }
        tap("fitness_history_show_month")
        inOctober.forEach { assertShown("fitness_session_${it.workout?.id}") }
    }

    @Test
    fun theArrowsWalkBackThroughTheMonthsAndNoFurtherForwardThanNow() = runComposeUiTest(testTimeout = 5.minutes) {
        show(FitnessFixtures.state(), Calls(), tab = FitnessTab.HISTORY, tall = true)
        // Already on the month it is: the way forward does nothing.
        tap("fitness_history_next")
        onNodeWithTag("fitness_history_month").assertTextEquals("October 2026")
        tap("fitness_history_previous")
        onNodeWithTag("fitness_history_month").assertTextEquals("September 2026")
        assertNotShown("fitness_session_${lastBack.workout?.id}")
        tap("fitness_history_this_month")
        onNodeWithTag("fitness_history_month").assertTextEquals("October 2026")
        assertShown("fitness_session_${lastBack.workout?.id}")
    }

    @Test
    fun aDayPickedInOneMonthIsNotCarriedIntoAnother() = runComposeUiTest(testTimeout = 5.minutes) {
        val state = FitnessFixtures.state()
        val lastChest = state.history.first { it.focus == WorkoutFocus.CHEST }
        show(state, Calls(), tab = FitnessTab.HISTORY, tall = true)
        tap("fitness_history_day_6")
        assertNotShown("fitness_session_${lastChest.workout?.id}")
        tap("fitness_history_previous")
        // September's list is the whole of September, not the 6th of October's.
        assertNotShown("fitness_history_show_month")
        assertNotShown("fitness_history_empty")
        tap("fitness_history_this_month")
        assertNotShown("fitness_history_show_month")
        assertShown("fitness_session_${lastChest.workout?.id}")
    }

    @Test
    fun setsLoggedOutsideAWorkoutLightTheirDayButAreNotCountedAsOne() = runComposeUiTest(testTimeout = 5.minutes) {
        val state = FitnessFixtures.state()
        // The last back day's sets again, the day after, with no workout round them.
        val loose = lastBack.copy(workout = null, epochDay = lastBack.epochDay + 1, startedAtEpochSeconds = lastBack.startedAtEpochSeconds + 86_400, durationSeconds = null)
        show(state.copy(history = listOf(loose) + state.history), Calls(), tab = FitnessTab.HISTORY, tall = true)
        onNodeWithTag("fitness_history_day_7").assert(hasContentDescription("October 7, 1 session logged"))
        assertShown("fitness_session_day_${loose.epochDay}")
        // Three workouts still, with the loose sets among the month's 28.
        onNodeWithTag("fitness_history_month_stats").assert(says("3"))
        onNodeWithTag("fitness_history_month_stats").assert(says("28"))
        tap("fitness_session_day_${loose.epochDay}")
        assertShown("fitness_session")
        onNodeWithTag("fitness_session_delete").assert(says("Delete these sets"))
    }

    @Test
    fun aWorkoutOpensFromTheHistoryAndIsDeletedOnASecondTap() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state(), calls, tab = FitnessTab.HISTORY, tall = true)
        tap("fitness_session_${lastBack.workout?.id}")
        assertShown("fitness_session")
        onNodeWithTag("fitness_session_stats").assert(says("55 min"))
        assertShown("fitness_session_lift_${FitnessFixtures.exercise("High row").id}")
        // No sensor was on for it.
        assertNotShown("fitness_session_heart")
        tap("fitness_session_delete")
        assertEquals(emptyList(), calls.deletedSessions)
        tap("fitness_session_delete")
        assertEquals(listOf(lastBack), calls.deletedSessions)
        assertNotShown("fitness_session")
        assertShown("fitness_history")
    }

    @Test
    fun aWorkoutLookedBackOnShowsItsHeartWhereASensorWasOnForItAndOpensItsExercises() = runComposeUiTest(testTimeout = 5.minutes) {
        show(FitnessFixtures.state(), Calls(), page = FitnessFixtures.sessionPage(), tall = true, heart = FitnessFixtures.heartAtRest())
        assertShown("fitness_session_heart")
        tap("fitness_session_lift_${FitnessFixtures.exercise("High row").id}")
        assertShown("fitness_exercise")
    }

    @Test
    fun theWorkoutInProgressIsCarriedOnWithFromTheHistory() = runComposeUiTest(testTimeout = 5.minutes) {
        val state = FitnessFixtures.state(working = true, resting = false)
        show(state, Calls(), tab = FitnessTab.HISTORY, tall = true)
        tap("fitness_session_${state.workout?.workout?.id}")
        assertShown("fitness_workout")
        assertNotShown("fitness_session")
    }

    @Test
    fun withNothingLoggedHistorySaysWhereWorkoutsWillLand() = runComposeUiTest(testTimeout = 5.minutes) {
        show(FitnessFixtures.empty, Calls(), tab = FitnessTab.HISTORY)
        onNodeWithTag("fitness_history_empty").assertTextEquals("Finish a workout and it lands here, on the day it was done.")
    }

    @Test
    fun aRecordIsAnnouncedAndATapSendsItAway() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state(working = true, flash = true), calls, page = FitnessPage.Workout)
        assertShown("fitness_record_banner")
        tap("fitness_record_banner")
        assertEquals(1, calls.flashDismissed)
    }

    // ---- Heart rate ---------------------------------------------------------------------------

    /** Inside something tappable, whose parts a screen reader hears as one: looked for among the parts. */
    private fun ComposeUiTest.assertShownWithin(tag: String) {
        onNodeWithTag(tag, useUnmergedTree = true).assertExists()
    }

    @Test
    fun whereThereIsNoSensorToBeHadAWorkoutShowsNothingOfTheHeart() = runComposeUiTest(testTimeout = 5.minutes) {
        show(FitnessFixtures.state(working = true), Calls(), page = FitnessPage.Workout)
        assertNotShown("fitness_heart")
        assertNotShown("fitness_heart_open")
        assertNotShown("fitness_rest_recovery")
    }

    @Test
    fun withNoSensorChosenAWorkoutOffersTheWayToConnectOne() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state(working = true), calls, page = FitnessPage.Workout, heart = FitnessFixtures.heartUnset())
        assertNotShown("fitness_heart")
        tap("fitness_heart_open")
        assertShown("fitness_heart_page")
        tap("fitness_heart_connect")
        assertEquals(1, calls.heartConnects)
        assertNotShown("fitness_heart_forget")
    }

    @Test
    fun aReadingIsShownWithItsZoneAndTheTimeInEach() = runComposeUiTest(testTimeout = 5.minutes) {
        show(FitnessFixtures.state(working = true), Calls(), page = FitnessPage.Workout, heart = FitnessFixtures.heart(bpm = 142))
        assertNotShown("fitness_heart_open")
        onNodeWithTag("fitness_heart").assert(hasContentDescription("Heart rate 142 beats a minute, zone 3, Moderate"))
        assertShownWithin("fitness_heart_strip")
        onNode(hasContentDescription("Zone 2, Light: 9 min"), useUnmergedTree = true).assertExists()
    }

    @Test
    fun theHeartPanelOpensThePageWhereTheSensorCanBeForgotten() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state(working = true), calls, page = FitnessPage.Workout, heart = FitnessFixtures.heart())
        tap("fitness_heart")
        assertShown("fitness_heart_page")
        // Linked already: nothing to connect, only to forget.
        assertNotShown("fitness_heart_connect")
        tap("fitness_heart_forget")
        assertEquals(1, calls.heartForgotten)
    }

    @Test
    fun aLostLinkSaysSoInPlaceOfTheReading() = runComposeUiTest(testTimeout = 5.minutes) {
        val lost = FitnessFixtures.heart(bpm = null, sensor = HeartSensorState.Lost(FitnessFixtures.band))
        show(FitnessFixtures.state(working = true), Calls(), page = FitnessPage.Workout, heart = lost)
        onNodeWithTag("fitness_heart_status", useUnmergedTree = true).assertTextEquals("Lost Fitbit Air. Trying again…")
    }

    @Test
    fun aChangeOfZoneIsWrittenOnThePanelAndTakesItselfAway() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state(working = true, resting = false), calls, page = FitnessPage.Workout, heart = FitnessFixtures.heart(bpm = 156, notice = true))
        onNodeWithTag("fitness_heart_notice", useUnmergedTree = true).assertExists()
        onNode(hasText("Up to zone 4 · Hard"), useUnmergedTree = true).assertExists()
        assertEquals(0, calls.noticesDismissed)
        mainClock.advanceTimeBy(4_000, ignoreFrameDuration = true)
        assertEquals(1, calls.noticesDismissed)
    }

    @Test
    fun aRestShowsTheHeartComingDown() = runComposeUiTest(testTimeout = 5.minutes) {
        show(FitnessFixtures.state(working = true), Calls(), page = FitnessPage.Workout, heart = FitnessFixtures.heart(bpm = 131, resting = true))
        onNodeWithTag("fitness_rest_recovery").assert(hasContentDescription("Heart rate 131, down 24 since the set"))
    }

    @Test
    fun aSensorIsChosenFromTheOnesFoundAndLeavingStopsTheLooking() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state(), calls, page = FitnessPage.Heart, heart = FitnessFixtures.heartSearching())
        assertShown("fitness_heart_found_0")
        tap("fitness_heart_found_1")
        assertEquals(listOf(FitnessFixtures.strap), calls.chosenSensors)
        tap("fitness_heart_stop")
        assertEquals(1, calls.heartSearchStops)
        tap("fitness_back")
        assertEquals(2, calls.heartSearchStops)
    }

    @Test
    fun theZonesAreShownForTheNumbersOnTheSteppersAndSavedOnlyWhenAsked() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state(), calls, page = FitnessPage.Heart, heart = FitnessFixtures.heart(), tall = true)
        // A maximum of 190 is what is saved: zone 5 is its top tenth.
        onNodeWithTag("fitness_heart_range_5").assertTextEquals("171–190 bpm")
        onNode(hasContentDescription("Higher max")).tap()
        settle()
        onNodeWithTag("fitness_heart_range_5").assertTextEquals("172–191 bpm")
        assertEquals(emptyList(), calls.heartProfiles)
        tap("fitness_heart_save")
        assertEquals(listOf(HeartProfile(maxBpm = 191)), calls.heartProfiles)
    }

    @Test
    fun anAgeEstimatesTheMaximumAndARestingRateMovesTheZonesUp() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state(), calls, page = FitnessPage.Heart, heart = FitnessFixtures.heartUnset(), tall = true)
        // Nothing saved: the age stepper stands at a round 30, which would make the maximum 208 - 21.
        assertShown("fitness_heart_age")
        onNodeWithTag("fitness_heart_range_5").assertTextEquals("168–187 bpm")
        tap("fitness_heart_use_resting")
        assertShown("fitness_heart_resting")
        // From a resting 60: 60 + 0.9 x (187 - 60).
        onNodeWithTag("fitness_heart_range_5").assertTextEquals("174–187 bpm")
        tap("fitness_heart_save")
        assertEquals(listOf(HeartProfile(age = 30, restingBpm = 60)), calls.heartProfiles)
    }

    @Test
    fun todayLooksBackOnTheLastWorkoutsHeartButNotWhileOneIsOpen() = runComposeUiTest(testTimeout = 5.minutes) {
        show(FitnessFixtures.state(), Calls(), heart = FitnessFixtures.heartAtRest(), tall = true)
        assertShown("fitness_heart_last")
        onNode(hasContentDescription("Zone 2, Light: 9 min")).assertExists()
    }

    @Test
    fun todayKeepsTheLastHeartOutOfTheWayOfAWorkoutInProgress() = runComposeUiTest(testTimeout = 5.minutes) {
        show(FitnessFixtures.state(working = true), Calls(), heart = FitnessFixtures.heartAtRest(), tall = true)
        assertNotShown("fitness_heart_last")
    }

    @Test
    fun progressLeadsToTheHeartPageOnlyWhereThereIsASensorToBeHad() = runComposeUiTest(testTimeout = 5.minutes) {
        show(FitnessFixtures.state(), Calls(), tab = FitnessTab.PROGRESS, heart = FitnessFixtures.heartUnset(), tall = true)
        tap("fitness_progress_heart")
        assertShown("fitness_heart_page")
    }

    @Test
    fun progressSaysNothingOfTheHeartWithoutBluetooth() = runComposeUiTest(testTimeout = 5.minutes) {
        show(FitnessFixtures.state(), Calls(), tab = FitnessTab.PROGRESS, tall = true)
        assertNotShown("fitness_progress_heart")
    }

    // ---- The figure that performs an exercise -------------------------------------------------

    @Test
    fun theOpenExerciseHasItsFigureAndShutItHasOnlyTheStillOnItsRow() = runComposeUiTest(testTimeout = 5.minutes) {
        // The rendered lifter, as the app has it until another is chosen: its frames are read from the app's resources.
        show(FitnessFixtures.state(working = true), Calls(), page = FitnessPage.Workout)
        assertNotShown("fitness_figure")
        assertShown("fitness_comparison")
        tap("fitness_demo_toggle")
        assertShown("fitness_figure")
        tap("fitness_exercise_row_${hackSquat.id}")
        assertNotShown("fitness_figure")
        // Another exercise opened has its own movement's figure in turn.
        val calf = "fitness_exercise_row_${FitnessFixtures.exercise("Calf machine").id}"
        onNodeWithTag("fitness_workout").performScrollToKey(FitnessFixtures.exercise("Calf machine").id)
        settle()
        onNodeWithTag("fitness_rest").assertIsDisplayed()
        tap(calf)
        assertShown("fitness_figure")
        assertShown("fitness_logger")
    }

    @Test
    fun theFigureDrawnLiveFromTheRigOpensWithItsExerciseToo() = runComposeUiTest(testTimeout = 5.minutes) {
        show(FitnessFixtures.state(working = true).copy(figureStyle = FigureStyle.FORGED), Calls(), page = FitnessPage.Workout)
        tap("fitness_demo_toggle")
        assertShown("fitness_figure")
        assertShown("fitness_logger")
    }

    @Test
    fun anExercisesPageShowsItsFigureAndChoosesWhichOneDrawsIt() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state().copy(figureStyle = FigureStyle.STONE), calls, page = FitnessPage.Lift(hackSquat.id))
        assertShown("fitness_figure")
        onNodeWithTag("fitness_figure_style_stone").assertIsSelected()
        onNodeWithTag("fitness_figure_style_true_3d").assertIsNotSelected()
        tap("fitness_figure_style_forged")
        assertEquals(listOf(FigureStyle.FORGED), calls.figureStyles)
    }

    @Test
    fun aFigureIsMarkedAsTheNearestOnlyWhereTheExercisesNameSaysNoMovement() = runComposeUiTest(testTimeout = 5.minutes) {
        // A hack squat is a squat by its name: the figure is its own, and nothing is said under it.
        show(FitnessFixtures.state(), Calls(), page = FitnessPage.Lift(hackSquat.id))
        assertShown("fitness_figure")
        assertNotShown("fitness_figure_nearest")
    }

    @Test
    fun anExerciseTheAppKnowsNoMovementForSaysItsFigureIsTheNearest() = runComposeUiTest(testTimeout = 5.minutes) {
        // The same exercise under a name that says nothing: on the legs shelf, the nearest figure is the squat.
        show(FitnessFixtures.renamed(FitnessFixtures.state(), "Hack squat", "Sled push"), Calls(), page = FitnessPage.Lift(hackSquat.id))
        assertShown("fitness_figure")
        onNodeWithTag("fitness_figure_nearest").assertTextEquals("Nearest figure: Squat")
    }

    // ---- Lifts --------------------------------------------------------------------------------

    @Test
    fun aLiftOpensItsPageAndThatOpensItsEditor() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state(), calls, tab = FitnessTab.LIFTS)
        assertShown("fitness_lifts")
        tap("fitness_lifts_legs")
        tap("fitness_lift_${hackSquat.id}")
        assertShown("fitness_exercise")
        tap("fitness_exercise_edit")
        assertShown("fitness_edit")
        // Deleting takes two taps: the first only asks.
        tap("fitness_edit_delete")
        assertEquals(emptyList(), calls.deletedExercises)
        tap("fitness_edit_delete")
        assertEquals(listOf(hackSquat.id), calls.deletedExercises)
        assertNotShown("fitness_edit")
        assertNotShown("fitness_exercise")
    }

    @Test
    fun anExerciseOnTheWrongShelfIsMovedFromTheWorkoutAndItsMuscleFollows() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state(working = true), calls, page = FitnessPage.Workout)
        tap("fitness_exercise_edit_${hackSquat.id}")
        assertShown("fitness_edit")
        tap("fitness_edit_shelf_chest")
        tap("fitness_edit_save")
        val saved = calls.saved.single()
        assertEquals(hackSquat.id, saved.id)
        assertEquals(BodyPart.CHEST, saved.bodyPart)
        assertEquals(Muscle.CHEST, saved.primary)
        // Back where the edit was opened from.
        assertShown("fitness_workout")
    }

    @Test
    fun theMuscleAnExerciseIsForCanBeSetOnItsOwn() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state(), calls, page = FitnessPage.Edit(hackSquat.id))
        tap("fitness_edit_muscle_glutes")
        tap("fitness_edit_save")
        val saved = calls.saved.single()
        assertEquals(BodyPart.LEGS, saved.bodyPart)
        assertEquals(Muscle.GLUTES, saved.primary)
        assertEquals(emptyList(), saved.secondary)
    }

    // ---- Progress -----------------------------------------------------------------------------

    @Test
    fun aNewPhaseTakesASecondDeliberateTap() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.state(), calls, tab = FitnessTab.PROGRESS)
        assertShown("fitness_progress")
        tap("fitness_phase_bulk")
        assertEquals(emptyList(), calls.phases)
        tap("fitness_phase_confirm")
        assertEquals(listOf(PhaseKind.BULK), calls.phases)
    }

    @Test
    fun aWeighInIsSavedFromWhereTheLastOneStood() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        val state = FitnessFixtures.state()
        show(state, calls, tab = FitnessTab.PROGRESS)
        tap("fitness_weight_log")
        tap("fitness_weight_save")
        assertEquals(listOf(state.bodyweight.latest!!.pounds), calls.weighed)
    }

    // ---- Bringing notes in --------------------------------------------------------------------

    @Test
    fun typedNotesAreHandedOverAndAPlanCanBeImported() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.importing(), calls, page = FitnessPage.Import)
        assertShown("fitness_import_preview")
        // Set straight through the field's text action, not typed: typing focuses the field and
        // opens an input session, and its keyboard hide when the page moves on can land off the
        // main thread on an emulator. What's checked is that the text reaches the app, not the IME.
        onNodeWithTag("fitness_import_text").performSemanticsAction(SemanticsActions.SetText) { it(AnnotatedString("x")) }
        settle()
        assertEquals(listOf("x"), calls.importTexts)
        tap("fitness_import_confirm")
        assertEquals(1, calls.importConfirmed)
    }

    @Test
    fun aManualPasteKeepsItsTextThroughLoadingAndRefresh() = runComposeUiTest(testTimeout = 5.minutes) {
        val review = FitnessFixtures.corrections()
        val state = mutableStateOf(FitnessFixtures.empty.copy(loaded = false))
        mainClock.autoAdvance = false
        setContent {
            FrigatePreview {
                CompositionLocalProvider(LocalFitnessShaders provides false) {
                    FitnessAppContent(
                        state.value,
                        FitnessActions(onImportText = {
                            assertEquals(review.import.text, it)
                            state.value = review.copy(loaded = false)
                        }),
                        initialPage = FitnessPage.Import,
                    )
                }
            }
        }
        settle()
        onNodeWithTag("fitness_import_text").performTextInput(review.import.text)
        settle()
        assertNotShown("fitness_import_confirm")
        onNodeWithTag("fitness_import_text").assert(hasText(review.import.text))
        state.value = review
        settle()
        assertShown("fitness_import_confirm")
        state.value = review.copy(nowEpochSeconds = review.nowEpochSeconds + 1)
        settle()
        onNodeWithTag("fitness_import_text").assert(hasText(review.import.text))
        assertShown("fitness_import_copy")
        assertNotShown("fitness_import_preview")
    }

    @Test
    fun clipboardCorrectionsCanBeReviewedAndConfirmedWithoutOpeningTheKeyboard() = runComposeUiTest(testTimeout = 5.minutes) {
        val review = FitnessFixtures.corrections()
        val state = mutableStateOf(FitnessFixtures.empty)
        val clipboard = object : ClipboardManager {
            override fun getText() = AnnotatedString(review.import.text)
            override fun setText(annotatedString: AnnotatedString) = error("Unexpected clipboard write")
        }
        val actions = FitnessActions(
            onImportText = {
                assertEquals(review.import.text, it)
                state.value = review
            },
            onConfirmImport = {
                state.value = FitnessFixtures.empty.copy(import = ImportState(importedExercises = 0, changedExercises = 2))
            },
        )
        mainClock.autoAdvance = false
        setContent {
            FrigatePreview {
                CompositionLocalProvider(LocalFitnessShaders provides false, LocalClipboardManager provides clipboard) {
                    FitnessAppContent(state.value, actions, initialPage = FitnessPage.Import)
                }
            }
        }
        settle()
        tap("fitness_import_paste")
        assertShown("fitness_import_copy")
        assertNotShown("fitness_import_text")
        onNode(hasText("Update Chest press machine · Chest")).assertExists()
        onNode(hasText("Archive Incline press machine and keep its history")).assertExists()
        tap("fitness_import_original")
        onNodeWithTag("fitness_import_text").assert(hasText(review.import.text))
        tap("fitness_import_confirm")
        onNode(hasText("Updated 2 exercises")).assertExists()
        assertNotShown("fitness_import_copy")
    }

    @Test
    fun aCopyOfALogShowsWhatItWouldAddInPlaceOfTheBoxToPasteInto() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.copying(), calls, page = FitnessPage.Import, tall = true)
        assertShown("fitness_import_copy")
        assertNotShown("fitness_import_text")
        assertNotShown("fitness_import_preview")
        tap("fitness_import_confirm")
        assertEquals(1, calls.importConfirmed)
    }

    @Test
    fun aCopyCanBePutDownWithoutBringingItIn() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls()
        show(FitnessFixtures.copying(), calls, page = FitnessPage.Import, tall = true)
        tap("fitness_import_copy_cancel")
        assertEquals(1, calls.importCleared)
        assertEquals(0, calls.importConfirmed)
        assertNotShown("fitness_import")
    }

    @Test
    fun aCopyWithNothingNewInItHasNothingToImport() = runComposeUiTest(testTimeout = 5.minutes) {
        val copying = FitnessFixtures.copying()
        val nothing = copying.copy(import = copying.import.copy(logCopy = copying.import.logCopy!!.copy(merge = LogMerge())))
        show(nothing, Calls(), page = FitnessPage.Import, tall = true)
        assertShown("fitness_import_copy")
        assertNotShown("fitness_import_confirm")
        assertShown("fitness_import_copy_cancel")
    }

    @Test
    fun aCopyThatCannotBeReadSaysSoAndOffersNothingToImport() = runComposeUiTest(testTimeout = 5.minutes) {
        show(FitnessFixtures.empty.copy(import = ImportState(text = "{\"percysafeTrainingLog\":1,", copyUnreadable = true)), Calls(), page = FitnessPage.Import, tall = true)
        assertShown("fitness_import_copy_unreadable")
        assertNotShown("fitness_import_confirm")
        assertNotShown("fitness_import_copy")
    }

    @Test
    fun liftsOffersToSendACopyOfTheLogOnlyWhereThereIsSomewhereToSendIt() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls().apply { canSendCopy = true }
        show(FitnessFixtures.state(), calls, tab = FitnessTab.LIFTS, tall = true)
        tap("fitness_lifts_send_copy")
        assertEquals(1, calls.copiesSent)
    }

    @Test
    fun liftsHasNoCopyToSendWithoutAShareSheet() = runComposeUiTest(testTimeout = 5.minutes) {
        show(FitnessFixtures.state(), Calls(), tab = FitnessTab.LIFTS, tall = true)
        assertShown("fitness_lifts_import")
        assertNotShown("fitness_lifts_send_copy")
    }

    @Test
    fun aLogWithNoExercisesButSomethingElseToCarryCanStillBeSent() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls().apply { canSendCopy = true }
        show(FitnessFixtures.empty.copy(copyable = true), calls, tab = FitnessTab.LIFTS, tall = true)
        tap("fitness_lifts_send_copy")
        assertEquals(1, calls.copiesSent)
    }

    @Test
    fun aCopyThatWasSentSaysNothingUnderTheButton() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls().apply { canSendCopy = true }
        show(FitnessFixtures.state(), calls, tab = FitnessTab.LIFTS, tall = true)
        assertNotShown("fitness_lifts_send_copy_unsent")
    }

    @Test
    fun aCopyThatCouldNotBeSentSaysSoUnderTheButton() = runComposeUiTest(testTimeout = 5.minutes) {
        val calls = Calls().apply { canSendCopy = true }
        show(FitnessFixtures.state().copy(copyUnsent = true), calls, tab = FitnessTab.LIFTS, tall = true)
        assertShown("fitness_lifts_send_copy")
        assertShown("fitness_lifts_send_copy_unsent")
    }

    @Test
    fun anEmptyLogHasNoCopyToSend() = runComposeUiTest(testTimeout = 5.minutes) {
        show(FitnessFixtures.empty, Calls().apply { canSendCopy = true }, tab = FitnessTab.LIFTS, tall = true)
        assertShown("fitness_lifts_import")
        assertNotShown("fitness_lifts_send_copy")
    }

    @Test
    fun unreadLinesPastTheFirstFewAreCountedNotDropped() = runComposeUiTest(testTimeout = 5.minutes) {
        val few = FitnessFixtures.importing()
        show(few, Calls(), page = FitnessPage.Import, tall = true)
        assertNotShown("fitness_import_skipped_more")
    }

    @Test
    fun aLongListOfUnreadLinesSaysHowManyMoreThereAre() = runComposeUiTest(testTimeout = 5.minutes) {
        val few = FitnessFixtures.importing()
        val many = few.copy(import = few.import.copy(plan = few.import.plan!!.copy(skipped = List(15) { "line $it" })))
        show(many, Calls(), page = FitnessPage.Import, tall = true)
        assertShown("fitness_import_skipped_more")
    }
}
