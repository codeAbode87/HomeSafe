package com.meticulouscreations.homesafe.uitest

import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.ComposeUiTest
import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.assertHasClickAction
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.test.v2.runComposeUiTest
import com.meticulouscreations.homesafe.fitness.HealthUiState
import com.meticulouscreations.homesafe.fitness.domain.GpsSignal
import com.meticulouscreations.homesafe.fitness.domain.NotRun
import com.meticulouscreations.homesafe.fitness.domain.NotRunReason
import com.meticulouscreations.homesafe.fitness.domain.Recording
import com.meticulouscreations.homesafe.fitness.domain.Run
import com.meticulouscreations.homesafe.fitness.domain.RunDetail
import com.meticulouscreations.homesafe.fitness.domain.RunWeek
import com.meticulouscreations.homesafe.fitness.domain.RunsBoard
import com.meticulouscreations.homesafe.fitness.ui.FitnessActions
import com.meticulouscreations.homesafe.fitness.ui.FitnessAppContent
import com.meticulouscreations.homesafe.fitness.ui.FitnessFixtures
import com.meticulouscreations.homesafe.fitness.ui.FitnessPage
import com.meticulouscreations.homesafe.fitness.ui.HealthFixtures
import com.meticulouscreations.homesafe.fitness.ui.LocalFitnessShaders
import com.meticulouscreations.homesafe.ui.preview.FrigatePreview
import kotlin.test.Test
import kotlin.test.assertEquals

@OptIn(ExperimentalTestApi::class)
@Suppress("TooManyFunctions") // a test per behaviour
class FitnessRunsUiTest {

    private val connected = HealthFixtures.connected()
    private val phone = connected.copy(canRecord = true, runs = RunsBoard())
    private val live = Recording("active", startEpochMillis = 1_800_000_000_000)
    private val paused = live.copy(paused = true, movingMillis = 605_000, meters = 1609.344)
    private val recording = mutableStateOf<Recording?>(null)
    private val local = Run("local", 1_790_000_000, 1_790_000_600, meters = 1609.344, seconds = 600, recorded = true)
    private val commands = mutableListOf<String>()
    private val opened = mutableListOf<String>()
    private val deleted = mutableListOf<String>()

    private fun ComposeUiTest.show(
        health: HealthUiState = phone,
        page: FitnessPage = FitnessPage.Runs,
        current: Recording? = null,
    ) {
        mainClock.autoAdvance = false
        recording.value = current
        val actions = FitnessActions(
            onStartRun = { commands += "start" },
            onPauseRun = { commands += "pause" },
            onResumeRun = { commands += "resume" },
            onFinishRun = { commands += "finish" },
            onDiscardRun = { commands += "discard" },
            onManageHealth = { commands += "manage" },
            onOpenRun = { opened += it },
            onDeleteRun = { deleted += it },
        )
        setContent {
            FrigatePreview {
                CompositionLocalProvider(LocalFitnessShaders provides false) {
                    FitnessAppContent(FitnessFixtures.empty, actions, initialPage = page, health = health, recording = recording.value)
                }
            }
        }
        settleScreen()
    }

    private fun ComposeUiTest.record(value: Recording) = show(page = FitnessPage.Recording, current = value)

    private fun ComposeUiTest.detail(run: Run = local, data: RunDetail? = RunDetail(run.id)) {
        show(phone.copy(runs = RunsBoard(runs = listOf(run)), detail = data), FitnessPage.Run(run.id))
    }

    @Test
    fun emptyHistoryOffersRecording() = runComposeUiTest {
        show()
        onNodeWithText("No runs yet", substring = true).assertExists()
        onNodeWithText("Start a run").assertHasClickAction()
    }

    @Test
    fun storeOnlyDeviceHasNoRecordControl() = runComposeUiTest {
        show(connected)
        onNodeWithText("Start a run").assertDoesNotExist()
        tapAndSettle(onNodeWithText("Open Health Connect"))
        assertEquals(listOf("manage"), commands)
    }

    @Test
    fun remoteHistoryDoesNotOfferLocalStoreSettings() = runComposeUiTest {
        show(connected.copy(fromPhoneAtEpochSeconds = 123))
        onNodeWithText("Runs come from your phone", substring = true).assertExists()
        onNodeWithText("Open Health Connect").assertDoesNotExist()
    }

    @Test
    fun exercisePermissionIsSeparateFromGpsRecording() = runComposeUiTest {
        show(phone.copy(granted = emptySet()))
        onNodeWithText("only the ones recorded on this phone", substring = true).assertExists()
        onNodeWithText("Start a run").assertHasClickAction()
    }

    @Test
    fun locationRefusalExplainsHowToRecover() = runComposeUiTest {
        show(phone.copy(locationRefused = true))
        onNodeWithText("needs your location to record a run", substring = true).assertExists()
        onNodeWithText("Start a run").assertHasClickAction()
    }

    @Test
    fun startingWaitsForLocationBeforeOpeningRecorder() = runComposeUiTest {
        show()
        tapAndSettle(onNodeWithText("Start a run"))
        assertEquals(listOf("start"), commands)
        onNodeWithText("Hold to finish").assertDoesNotExist()
        runOnIdle { recording.value = live }
        settleScreen()
        onNodeWithText("Hold to finish").assertHasClickAction()
    }

    @Test
    fun alreadyRecordingOffersReentryInsteadOfRestart() = runComposeUiTest {
        show(current = live)
        onNodeWithText("Start a run").assertDoesNotExist()
        tapAndSettle(onNodeWithText("Recording a run"))
        onNodeWithText("Pause").assertHasClickAction()
        assertEquals(emptyList(), commands)
    }

    @Test
    fun pausedBannerReopensPausedControls() = runComposeUiTest {
        show(current = paused)
        tapAndSettle(onNodeWithText("Run paused"))
        onNodeWithText("Resume").assertHasClickAction()
        onNodeWithText("Pause").assertDoesNotExist()
    }

    @Test
    fun searchingForGpsDoesNotPreventPausing() = runComposeUiTest {
        record(live)
        onNodeWithText("Finding GPS…").assertExists()
        tapAndSettle(onNodeWithText("Pause"))
        assertEquals(listOf("pause"), commands)
    }

    @Test
    fun signalLossExplainsDistanceFreeze() = runComposeUiTest {
        record(live.copy(signal = GpsSignal.LOST))
        onNodeWithText("GPS lost", substring = true).assertExists()
        onNodeWithText("Finding GPS…").assertDoesNotExist()
    }

    @Test
    fun movingRunCannotBeDiscarded() = runComposeUiTest {
        record(live)
        onNodeWithText("Throw this run away").assertDoesNotExist()
        tapAndSettle(onNodeWithText("Hold to finish"))
        assertEquals(emptyList(), commands)
        onNodeWithText("Hold to finish").performSemanticsAction(SemanticsActions.OnLongClick)
        settleScreen()
        assertEquals(listOf("finish"), commands)
        onNodeWithText("Hold to finish").assertDoesNotExist()
    }

    @Test
    fun pauseStopsTheClockAndPreservesAveragePace() = runComposeUiTest {
        record(paused)
        onNodeWithText("10:05").assertExists()
        onNodeWithText("10:05 /mi").assertExists()
        onNodeWithText("Finding GPS…").assertDoesNotExist()
    }

    @Test
    fun elapsedTimeCanCrossAnHour() = runComposeUiTest {
        record(paused.copy(movingMillis = 3_661_000))
        onNodeWithText("1:01:01").assertExists()
    }

    @Test
    fun resumeDoesNotStartANewRun() = runComposeUiTest {
        record(paused)
        tapAndSettle(onNodeWithText("Resume"))
        assertEquals(listOf("resume"), commands)
    }

    @Test
    fun discardFirstRequiresConfirmation() = runComposeUiTest {
        record(paused)
        tapAndSettle(onNodeWithText("Throw this run away"))
        assertEquals(emptyList(), commands)
        tapAndSettle(onNodeWithText("Tap again to throw it away"))
        assertEquals(listOf("discard"), commands)
        onNodeWithText("Resume").assertDoesNotExist()
    }

    @Test
    fun finishFromPausedHistoryReturnsToRuns() = runComposeUiTest {
        show(current = paused)
        tapAndSettle(onNodeWithText("Run paused"))
        onNodeWithText("Hold to finish").performSemanticsAction(SemanticsActions.OnLongClick)
        settleScreen()
        onNodeWithText("Run paused").assertExists()
        onNodeWithText("Hold to finish").assertDoesNotExist()
        assertEquals(listOf("finish"), commands)
    }

    @Test
    fun localRunNeedsExplicitDeleteConfirmation() = runComposeUiTest {
        detail()
        tapAndSettle(onNodeWithText("Delete run"))
        assertEquals(emptyList(), deleted)
        tapAndSettle(onNodeWithText("Tap again to delete for good"))
        assertEquals(listOf("local"), deleted)
    }

    @Test
    fun importedRunsAreReadOnly() = runComposeUiTest {
        detail(local.copy(recorded = false))
        onNodeWithText("Delete run").assertDoesNotExist()
        onNodeWithText("Recorded on this phone").assertDoesNotExist()
        onNodeWithText("10:00 /mi").assertExists()
    }

    @Test
    fun staleRunDetailKeepsLoadingInsteadOfShowingOldSplits() = runComposeUiTest {
        detail(data = HealthFixtures.connected(opened = "run-1").detail)
        onNodeWithText("Reading the run…").assertExists()
        onNodeWithText("SPLITS").assertDoesNotExist()
    }

    @Test
    fun autoStopExplainsExtraRecordingTime() = runComposeUiTest {
        detail(data = RunDetail(local.id, recordedOnSeconds = 180))
        onNodeWithText("Ended for you", substring = true).assertExists()
        onNodeWithText("3 min after", substring = true).assertExists()
    }

    @Test
    fun cadenceAndClimbUseRunDurationAndFeet() = runComposeUiTest {
        detail(local.copy(steps = 1600, climbMeters = 100.0))
        onNodeWithText("160 spm").assertExists()
        onNodeWithText("328 ft").assertExists()
    }

    @Test
    fun heartStatsDoNotRequireATrack() = runComposeUiTest {
        detail(local.copy(averageBpm = 132, peakBpm = 166), data = null)
        onNodeWithText("132 bpm").assertExists()
        onNodeWithText("166 bpm").assertExists()
        onNodeWithText("Reading the run…").assertExists()
    }

    @Test
    fun distanceOnlyRunHasNoInventedCadence() = runComposeUiTest {
        detail()
        onNodeWithText("Cadence", ignoreCase = true).assertDoesNotExist()
        onNodeWithText("Climb", ignoreCase = true).assertDoesNotExist()
        onNodeWithText("Recorded on this phone").assertExists()
    }

    @Test
    fun excludedWalkCanStillOpenWithAReason() = runComposeUiTest {
        show(phone.copy(runs = RunsBoard(notRuns = listOf(NotRun(local, NotRunReason.WALK)))))
        onNodeWithText("aren't in your miles", substring = true).assertExists()
        tapAndSettle(onNodeWithText("Walk"))
        assertEquals(listOf("local"), opened)
        onNodeWithText("walking pace the whole way", substring = true).assertExists()
    }

    @Test
    fun weeklyChartGivesTheCurrentWeekInWords() = runComposeUiTest {
        show(phone.copy(runs = RunsBoard(weeks = listOf(RunWeek(0), RunWeek(7, 1609.344, 600, 1)))))
        onNodeWithContentDescription("Miles a week over the last 2 weeks. This week, 1", substring = true).assertExists()
    }

    @Test
    fun fastestAndLongestCanBelongToTheSameRun() = runComposeUiTest {
        show(phone.copy(runs = RunsBoard(listOf(local), fastestId = local.id, longestId = local.id)))
        onNodeWithText("Longest").assertExists()
        onNodeWithText("Fastest pace").assertExists()
    }

    @Test
    fun timedRunWithoutDistanceStillShowsItsDuration() = runComposeUiTest {
        show(phone.copy(runs = RunsBoard(listOf(local.copy(meters = 0.0)))))
        onNodeWithText("10:00").assertExists()
        onNodeWithText(" /mi", substring = true).assertDoesNotExist()
    }
}
