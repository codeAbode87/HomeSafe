package com.meticulouscreations.homesafe.uitest

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.ComposeUiTest
import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertIsNotSelected
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.hasAnyDescendant
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isSelectable
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.test.v2.runComposeUiTest
import androidx.compose.ui.unit.dp
import androidx.navigationevent.DirectNavigationEventInput
import androidx.navigationevent.NavigationEvent
import androidx.navigationevent.NavigationEventDispatcher
import androidx.navigationevent.NavigationEventDispatcherOwner
import androidx.navigationevent.compose.LocalNavigationEventDispatcherOwner
import com.meticulouscreations.homesafe.atlas.AtlasUiState
import com.meticulouscreations.homesafe.atlas.domain.AtlasProblem
import com.meticulouscreations.homesafe.atlas.domain.AtlasServerStatus
import com.meticulouscreations.homesafe.atlas.domain.AtlasSetupProblem
import com.meticulouscreations.homesafe.atlas.domain.CivilDate
import com.meticulouscreations.homesafe.atlas.ui.AtlasActions
import com.meticulouscreations.homesafe.atlas.ui.AtlasAppContent
import com.meticulouscreations.homesafe.atlas.ui.AtlasFixtures
import com.meticulouscreations.homesafe.atlas.ui.AtlasLockScreen
import com.meticulouscreations.homesafe.atlas.ui.AtlasPage
import com.meticulouscreations.homesafe.atlas.ui.AtlasTab
import com.meticulouscreations.homesafe.atlas.ui.LocalAtlasShaders
import com.meticulouscreations.homesafe.finance.FinanceLockUiState
import com.meticulouscreations.homesafe.text.asUiText
import com.meticulouscreations.homesafe.ui.AppSectionsHost
import com.meticulouscreations.homesafe.ui.LocalAppSections
import com.meticulouscreations.homesafe.ui.preview.FrigatePreview
import com.meticulouscreations.homesafe.weather.ui.NoTiles
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.biometric_name_fingerprint
import kotlin.test.Test
import kotlin.test.assertEquals

@OptIn(ExperimentalTestApi::class)
@Suppress("TooManyFunctions") // a test per behaviour
class AtlasNavigationUiTest {

    private val state = AtlasFixtures.state
    private val work = AtlasPage.PlaceDetail(AtlasFixtures.work.key)
    private val sections = AppSectionsHost()
    private val input = DirectNavigationEventInput()
    private val owner = object : NavigationEventDispatcherOwner {
        override val navigationEventDispatcher = NavigationEventDispatcher().also { it.addInput(input) }
    }
    private var closed = 0

    private fun ComposeUiTest.show(
        page: AtlasPage? = null,
        tab: AtlasTab = AtlasTab.PLACES,
        data: AtlasUiState = state,
        wide: Boolean = false,
    ) {
        mainClock.autoAdvance = false
        val actions = AtlasActions(onClose = { closed++ })
        setContent {
            FrigatePreview {
                CompositionLocalProvider(
                    LocalAtlasShaders provides false,
                    LocalNavigationEventDispatcherOwner provides owner,
                    LocalAppSections provides if (wide) sections else null,
                ) {
                    Box(Modifier.fillMaxSize()) {
                        Box(Modifier.requiredSize(if (wide) 960.dp else 400.dp, 1000.dp)) {
                            AtlasAppContent(data, NoTiles, actions, initialTab = tab, initialPage = page)
                        }
                    }
                }
            }
        }
        settleScreen()
    }

    private fun ComposeUiTest.beginBack() {
        runOnIdle { input.backStarted(NavigationEvent(swipeEdge = NavigationEvent.EDGE_LEFT, progress = 0f)) }
        mainClock.advanceTimeByFrame()
        runOnIdle { input.backProgressed(NavigationEvent(swipeEdge = NavigationEvent.EDGE_LEFT, progress = 0.6f)) }
        mainClock.advanceTimeBy(100)
    }

    private fun ComposeUiTest.sync(server: AtlasServerStatus) =
        show(AtlasPage.Sync, data = state.copy(sync = state.sync.copy(server = server)))

    private fun ComposeUiTest.button(label: String) = onNode(hasClickAction() and hasAnyDescendant(hasContentDescription(label)))

    private fun ComposeUiTest.lock(available: Boolean, checking: Boolean = false) {
        mainClock.autoAdvance = false
        val lock = FinanceLockUiState(true, true, available, Res.string.biometric_name_fingerprint, checking)
        setContent {
            FrigatePreview {
                CompositionLocalProvider(LocalAtlasShaders provides false) {
                    AtlasLockScreen(lock, onUnlock = {})
                }
            }
        }
        settleScreen()
    }

    @Test
    fun cancelledSwipeKeepsThePlaceAndItsYear() = runComposeUiTest {
        show(work)
        tapAndSettle(onNodeWithTag("atlas_place_year_2024"))
        beginBack()
        runOnIdle { input.backCancelled() }
        settleScreen()
        onNodeWithTag("atlas_place_year_2024").assertIsSelected()
        assertEquals(0, closed)
    }

    @Test
    fun completedSwipePopsOnlyTheDetail() = runComposeUiTest {
        show(work)
        beginBack()
        runOnIdle { input.backCompleted() }
        settleScreen()
        onNodeWithText("Search places").assertExists()
        onNodeWithContentDescription("Back").assertDoesNotExist()
        assertEquals(0, closed)
    }

    @Test
    fun swipeExposesTheDestinationBeforeRelease() = runComposeUiTest {
        show(work)
        beginBack()
        onNodeWithText("Search places").assertExists()
        onNodeWithContentDescription("Back").assertExists()
        runOnIdle { input.backCancelled() }
        settleScreen()
        onNodeWithText("Search places").assertDoesNotExist()
    }

    @Test
    fun sidebarReplacesFloatingTabsAndClose() = runComposeUiTest {
        show(wide = true)
        assertEquals(AtlasTab.entries.map { it.label }, sections.sections.map { it.label })
        assertEquals(AtlasTab.PLACES.ordinal, sections.selected)
        onNodeWithContentDescription("Close Atlas").assertDoesNotExist()
        onNodeWithText("Patterns").assertDoesNotExist()
    }

    @Test
    fun sidebarJumpFromDetailClearsBackStack() = runComposeUiTest {
        show(work, wide = true)
        assertEquals(-1, sections.selected)
        onNodeWithContentDescription("Back").assertExists()
        runOnIdle { sections.select(AtlasTab.TRIPS.ordinal) }
        settleScreen()
        onNodeWithText("Sunridge, NV").assertExists()
        onNodeWithContentDescription("Back").assertDoesNotExist()
        assertEquals(AtlasTab.TRIPS.ordinal, sections.selected)
    }

    @Test
    fun emptyAtlasWithholdsSidebarDestinations() = runComposeUiTest {
        show(data = AtlasUiState(loaded = true), wide = true)
        assertEquals(emptyList(), sections.sections)
        onNodeWithText("No history here yet").assertExists()
    }

    @Test
    fun placeYearCanBeDeselectedToRestoreRecentVisits() = runComposeUiTest {
        show(work)
        val year = onNodeWithTag("atlas_place_year_2024")
        tapAndSettle(year)
        onNodeWithText("VISITS IN 2024").assertExists()
        tapAndSettle(year)
        year.assertIsNotSelected()
        onNodeWithText("LATEST VISITS").assertExists()
    }

    @Test
    fun emptySearchCanBeClearedWithoutLeavingPlaces() = runComposeUiTest {
        show()
        onNode(hasSetTextAction()).performTextInput("NoSuchBuilding")
        settleScreen()
        onNodeWithText("No places match").assertExists()
        tapAndSettle(button("Clear the search"))
        onNodeWithText("Northfield Works").assertExists()
        onNodeWithText("No places match").assertDoesNotExist()
    }

    @Test
    fun newestTripOnlyOffersEarlierHistory() = runComposeUiTest {
        show(AtlasPage.TripDetail(state.analysis.trips.first().start), AtlasTab.TRIPS)
        button("Later trip").assertIsNotEnabled()
        tapAndSettle(button("Earlier trip"))
        onNodeWithText("Lakemont, WI").assertExists()
        button("Earlier trip").assertIsNotEnabled()
    }

    @Test
    fun tripSteppingDoesNotPushAnotherDetail() = runComposeUiTest {
        show(AtlasPage.TripDetail(state.analysis.trips.last().start), AtlasTab.TRIPS)
        tapAndSettle(button("Later trip"))
        tapAndSettle(button("Back"))
        onNode(hasText("Trips") and isSelectable()).assertIsSelected()
        onNodeWithText("Lakemont, WI").assertExists()
    }

    @Test
    fun dayWithoutVisitsCannotReplay() = runComposeUiTest {
        show(AtlasPage.Day(AtlasFixtures.firstDay - 40))
        onNodeWithText("Nothing on record for this day").assertExists()
        onNodeWithContentDescription("Replay the day").assertDoesNotExist()
    }

    @Test
    fun replayCanBePaused() = runComposeUiTest {
        show(AtlasPage.Day(CivilDate.dayOf(2025, 5, 13)))
        tapAndSettle(button("Replay the day"))
        tapAndSettle(button("Pause"))
        button("Replay the day").assertIsEnabled()
    }

    @Test
    fun syncReportsYearProgressAndBlocksRepeatRequests() = runComposeUiTest {
        show(AtlasPage.Sync, data = state.copy(sync = state.sync.copy(syncing = true, yearsDone = 2, yearsTotal = 5)))
        onNodeWithText("Fetching year 2 of 5…").assertExists()
        onNodeWithText("Look for a new export").assertIsNotEnabled()
    }

    @Test
    fun signedOutCannotCheckForExports() = runComposeUiTest {
        show(AtlasPage.Sync, data = state.copy(sync = state.sync.copy(problem = AtlasProblem.SIGNED_OUT, message = "Offline".asUiText())))
        onNodeWithText("Offline").assertExists()
        onNodeWithText("Look for a new export").assertIsNotEnabled()
    }

    @Test
    fun unsharedFolderNamesTheViewerToAdd() = runComposeUiTest {
        sync(AtlasFixtures.server.copy(driveProblem = AtlasSetupProblem.NOT_SHARED))
        onNodeWithText("Share it, as a viewer", substring = true).assertExists()
        onNodeWithText(requireNotNull(AtlasFixtures.server.serviceAccount)).assertExists()
    }

    @Test
    fun failedImportIncludesDiagnostic() = runComposeUiTest {
        sync(AtlasFixtures.server.copy(driveProblem = AtlasSetupProblem.FAILED, driveMessage = "Unreadable sample"))
        onNodeWithText("couldn't read the export", substring = true).assertExists()
        onNodeWithText("Unreadable sample").assertExists()
    }

    @Test
    fun disabledPlacesApiDoesNotExposeTechnicalDetails() = runComposeUiTest {
        sync(AtlasFixtures.server.copy(namingProblem = AtlasSetupProblem.API_DISABLED, namingMessage = "Raw response"))
        onNodeWithText("Places API (New) is switched off", substring = true).assertExists()
        onNodeWithText("Raw response").assertDoesNotExist()
    }

    @Test
    fun missingNamingKeyExplainsFallbackToTown() = runComposeUiTest {
        sync(AtlasFixtures.server.copy(namingConfigured = false))
        onNodeWithText("places go by their town", substring = true).assertExists()
        onNodeWithText("places named", substring = true).assertDoesNotExist()
    }

    @Test
    fun offlineWithoutBiometricsHasNoUnlockAction() = runComposeUiTest {
        lock(available = false)
        onNodeWithText("Atlas opens again when the server answers", substring = true).assertExists()
        onNodeWithText("Unlock with", substring = true).assertDoesNotExist()
    }

    @Test
    fun pendingBiometricPromptDisablesRepeatUnlock() = runComposeUiTest {
        lock(available = true, checking = true)
        onNodeWithText("Unlock with", substring = true).assertIsNotEnabled()
    }
}
