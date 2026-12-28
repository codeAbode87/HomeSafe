package com.meticulouscreations.homesafe.uitest

import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.ComposeUiTest
import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.assertHasClickAction
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertIsNotSelected
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.hasAnyDescendant
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isSelectable
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.test.v2.runComposeUiTest
import androidx.compose.ui.text.AnnotatedString
import com.meticulouscreations.homesafe.charging.ChargingUiState
import com.meticulouscreations.homesafe.charging.ui.ChargingActions
import com.meticulouscreations.homesafe.charging.ui.ChargingAppContent
import com.meticulouscreations.homesafe.charging.ui.ChargingPage
import com.meticulouscreations.homesafe.charging.ui.ChargingTab
import com.meticulouscreations.homesafe.text.asUiText
import kotlin.test.Test
import kotlin.test.assertEquals
import com.meticulouscreations.homesafe.charging.ui.ChargingFixtures as Fixtures

@OptIn(ExperimentalTestApi::class)
@Suppress("TooManyFunctions") // a test per behaviour
class ChargingAppUiTest {

    private val loaded = Fixtures.state()
    private val shortList = Fixtures.state(Fixtures.summary.copy(sessions = Fixtures.sessions.take(1)))
    private val opened = mutableListOf<Long>()
    private val plans = mutableListOf<String>()
    private val saved = mutableListOf<Triple<Long, Double?, String?>>()
    private var refreshes = 0
    private var closes = 0
    private var more = 0
    private var consumed = 0

    private fun ComposeUiTest.show(
        state: ChargingUiState = loaded,
        tab: ChargingTab = ChargingTab.OVERVIEW,
        page: ChargingPage? = null,
        asked: String? = null,
    ) {
        mainClock.autoAdvance = false
        val actions = ChargingActions(
            onClose = { closes++ },
            onRefresh = { refreshes++ },
            onLoadMore = { more++ },
            onOpenCharge = { opened += it },
            onChoosePlan = { plans += it },
            onSaveCharge = { id, cost, note -> saved += Triple(id, cost, note) },
        )
        setContent {
            MaterialTheme {
                ChargingAppContent(state, actions, initialTab = tab, initialPage = page, askedCar = asked, onShowAskedCar = { consumed++ })
            }
        }
        settleScreen()
    }

    private fun ComposeUiTest.charge(id: Long, state: ChargingUiState = loaded) = show(state, page = ChargingPage.Charge(id))

    private fun ComposeUiTest.edit(field: String, value: String) {
        onNodeWithTag("charging_charge_${field}_field").performSemanticsAction(SemanticsActions.SetText) { it(AnnotatedString(value)) }
        settleScreen()
    }

    private fun ComposeUiTest.button(label: String) = onNode(hasClickAction() and hasAnyDescendant(hasContentDescription(label)))

    private fun ComposeUiTest.plan(label: String) = onNode(hasText(label) and hasClickAction())

    @Test
    fun firstRequestHasNoUnusableNavigation() = runComposeUiTest {
        show(ChargingUiState())
        onNodeWithText("Asking the server…").assertExists()
        onNodeWithText("Overview").assertDoesNotExist()
        onNodeWithText("Retry").assertDoesNotExist()
    }

    @Test
    fun initialFailureOffersAnotherAttempt() = runComposeUiTest {
        show(ChargingUiState(error = "Offline".asUiText()))
        onNodeWithText("Offline").assertExists()
        tapAndSettle(onNodeWithText("Retry"))
        assertEquals(1, refreshes)
    }

    @Test
    fun refreshFailureKeepsTheCurrentTab() = runComposeUiTest {
        show(loaded.copy(error = "Offline".asUiText()), ChargingTab.RATES)
        onNodeWithText("Offline").assertExists()
        onNodeWithText("YOUR PLAN").assertExists()
        tapAndSettle(onNodeWithText("Retry"))
        assertEquals(1, refreshes)
    }

    @Test
    fun closeAtRootLeavesCharging() = runComposeUiTest {
        show()
        tapAndSettle(button("Close Charging"))
        assertEquals(1, closes)
    }

    @Test
    fun manualRefreshRequestsFreshHistory() = runComposeUiTest {
        show()
        tapAndSettle(button("Refresh"))
        assertEquals(1, refreshes)
    }

    @Test
    fun emptyHouseholdShowsSetupInsteadOfMonthControls() = runComposeUiTest {
        show(Fixtures.emptyState)
        onNodeWithText("No charges yet").assertExists()
        onNodeWithText("STILL TO SET UP").assertExists()
        onNodeWithContentDescription("Earlier month").assertDoesNotExist()
    }

    @Test
    fun liveCardShowsBothBatteryAndTarget() = runComposeUiTest {
        show()
        onNodeWithText("57% of 80%").assertExists()
        onNodeWithText("Sam, charging", substring = true).assertDoesNotExist()
    }

    @Test
    fun liveCardFetchesTheInProgressCharge() = runComposeUiTest {
        show()
        tapAndSettle(onNodeWithText("Alex, charging", substring = true))
        assertEquals(listOf(10L), opened)
        onNodeWithText("Fetching this charge…").assertExists()
    }

    @Test
    fun newestMonthHasNoForwardControl() = runComposeUiTest {
        show()
        onNodeWithContentDescription("Later month").assertDoesNotExist()
        button("Earlier month").assertHasClickAction()
        onNodeWithText("over 20 charges", substring = true).assertExists()
    }

    @Test
    fun previousMonthDisclosesUnmatchedCardCosts() = runComposeUiTest {
        show()
        tapAndSettle(button("Earlier month"))
        onNodeWithText("on the cards for Superchargers", substring = true).assertExists()
        onNodeWithText("over 17 charges", substring = true).assertExists()
    }

    @Test
    fun returnToNewestMonthRestoresTheBill() = runComposeUiTest {
        show()
        tapAndSettle(button("Earlier month"))
        tapAndSettle(button("Later month"))
        onNodeWithText("$240.00 paid to Example Power", substring = true).assertExists()
        onNodeWithText("on the cards for Superchargers", substring = true).assertDoesNotExist()
    }

    @Test
    fun historyBeforeHomeRecordingExplainsMissingCosts() = runComposeUiTest {
        show()
        repeat(2) { tapAndSettle(button("Earlier month")) }
        onNodeWithText("Charging at home wasn't being recorded yet", substring = true).assertExists()
        onNodeWithText("CHARGING AT HOME").assertDoesNotExist()
    }

    @Test
    fun oldestMonthStopsAndOmitsEmptyCarBreakdown() = runComposeUiTest {
        show()
        repeat(3) { tapAndSettle(button("Earlier month")) }
        onNodeWithContentDescription("Earlier month").assertDoesNotExist()
        onNodeWithText("BY CAR").assertDoesNotExist()
    }

    @Test
    fun homeBreakdownOpensTheRatesTab() = runComposeUiTest {
        show()
        tapAndSettle(onNodeWithText("CHARGING AT HOME"))
        onNodeWithText("Rates").assertIsSelected()
        onNodeWithText("YOUR PLAN").assertExists()
    }

    @Test
    fun carBreakdownHidesTabsUntilBack() = runComposeUiTest {
        show()
        tapAndSettle(onNodeWithText("Alex"))
        onNodeWithText("SO FAR").assertExists()
        onNodeWithText("Overview").assertDoesNotExist()
        tapAndSettle(button("Back"))
        onNodeWithText("Overview").assertIsSelected()
        assertEquals(0, closes)
    }

    @Test
    fun carHistoryLinksToFilteredList() = runComposeUiTest {
        show(page = ChargingPage.Car("car_b"))
        tapAndSettle(onNodeWithText("See this car's charges"))
        onNodeWithText("Sam").assertIsSelected()
        onNodeWithText("Charges").assertIsSelected()
        onNodeWithContentDescription("Back").assertDoesNotExist()
    }

    @Test
    fun unknownCarHasNoInventedTotals() = runComposeUiTest {
        show(page = ChargingPage.Car("gone"))
        onNodeWithText("No charges here yet.").assertExists()
        onNodeWithText("SO FAR").assertDoesNotExist()
    }

    @Test
    fun linkClearsAnOpenPageAndSelectsItsCar() = runComposeUiTest {
        show(page = ChargingPage.Charge(9), asked = "car_a")
        onNodeWithText("Alex").assertIsSelected()
        onNodeWithContentDescription("Back").assertDoesNotExist()
        assertEquals(1, consumed)
    }

    @Test
    fun unknownLinkedCarCanBeCleared() = runComposeUiTest {
        show(shortList, asked = "absent")
        onNodeWithText("No charges here yet.").assertExists()
        tapAndSettle(onNodeWithText("All cars"))
        onNodeWithText("26.9 kWh").assertExists()
        onNodeWithText("All cars").assertDoesNotExist()
    }

    @Test
    fun oneCarNeedsNoCarPicker() = runComposeUiTest {
        show(shortList, ChargingTab.CHARGES)
        onNodeWithText("Alex").assertDoesNotExist()
        onNodeWithText("All").assertIsSelected()
        onNodeWithText("26.9 kWh").assertExists()
    }

    @Test
    fun fastChargingIncludesSuperchargers() = runComposeUiTest {
        show(tab = ChargingTab.CHARGES)
        tapAndSettle(onNodeWithText("Fast charging"))
        onNodeWithText("Fast charging").assertIsSelected()
        onNodeWithText("All").assertIsNotSelected()
        onNodeWithText("Example Plaza").assertExists()
        onNodeWithText("26.9 kWh").assertDoesNotExist()
    }

    @Test
    fun placeAndCarFiltersIntersect() = runComposeUiTest {
        show(tab = ChargingTab.CHARGES)
        tapAndSettle(onNodeWithText("Fast charging"))
        tapAndSettle(onNodeWithText("Sam"))
        onNodeWithText("No charges here yet.").assertExists()
        onNodeWithText("Example Plaza").assertDoesNotExist()
    }

    @Test
    fun tappingSelectedCarAgainPreservesPlace() = runComposeUiTest {
        show(tab = ChargingTab.CHARGES)
        tapAndSettle(onNode(hasText("Elsewhere") and isSelectable()))
        tapAndSettle(onNodeWithText("Alex"))
        tapAndSettle(onNodeWithText("Alex"))
        onNode(hasText("Elsewhere") and isSelectable()).assertIsSelected()
        onNodeWithText("No price").assertExists()
        onNodeWithText("All cars").assertDoesNotExist()
    }

    @Test
    fun filteredRowOpensTheMatchingSession() = runComposeUiTest {
        show(tab = ChargingTab.CHARGES)
        tapAndSettle(onNodeWithText("Fast charging"))
        tapAndSettle(onNodeWithText("Example Plaza"))
        assertEquals(listOf(7L), opened)
        onNodeWithText("Tesla's receipt").assertExists()
    }

    @Test
    fun moreIsAvailableEvenWhenNoVisibleChargeMatches() = runComposeUiTest {
        show(shortList, ChargingTab.CHARGES)
        tapAndSettle(onNode(hasText("Elsewhere") and isSelectable()))
        tapAndSettle(onNodeWithText("Show older charges"))
        assertEquals(1, more)
    }

    @Test
    fun paginationCannotBeRequestedTwice() = runComposeUiTest {
        show(shortList.copy(loadingMore = true), ChargingTab.CHARGES)
        onNodeWithText("Show older charges").assertIsNotEnabled()
    }

    @Test
    fun olderResultsJoinTheFilteredList() = runComposeUiTest {
        show(shortList.copy(older = listOf(Fixtures.sessions[2]), moreSessions = false), ChargingTab.CHARGES)
        tapAndSettle(onNodeWithText("Fast charging"))
        onNodeWithText("Example Plaza").assertExists()
        onNodeWithText("Show older charges").assertDoesNotExist()
    }

    @Test
    fun ratesWithoutPlansExplainDeferredPricing() = runComposeUiTest {
        show(Fixtures.emptyState, ChargingTab.RATES)
        onNodeWithText("aren't on the server yet", substring = true).assertExists()
        onNodeWithText("YOUR PLAN").assertDoesNotExist()
        onNodeWithText("WHEN YOU CHARGE AT HOME").assertDoesNotExist()
    }

    @Test
    fun currentRateIsSelectedAndCannotBeResubmitted() = runComposeUiTest {
        show(tab = ChargingTab.RATES)
        plan("Standard residential").assertIsSelected().assertIsNotEnabled()
    }

    @Test
    fun choosingAnAlternativeReportsItsPlanId() = runComposeUiTest {
        show(tab = ChargingTab.RATES)
        tapAndSettle(plan("EV time of use").assertIsNotSelected())
        assertEquals(listOf("ev_tou"), plans)
    }

    @Test
    fun savingLocksTheAlternativeToo() = runComposeUiTest {
        show(loaded.copy(saving = true), ChargingTab.RATES)
        plan("EV time of use").assertIsNotEnabled()
    }

    @Test
    fun tieredPricingExplainsMarginalRate() = runComposeUiTest {
        show(tab = ChargingTab.RATES)
        onNodeWithText("Tier II, above the baseline").assertExists()
        onNodeWithText("The car is priced at Tier II", substring = true).assertExists()
    }

    @Test
    fun usageChartReportsPeakShare() = runComposeUiTest {
        show(tab = ChargingTab.RATES)
        onNodeWithText("WHEN YOU CHARGE AT HOME").assertExists()
        onNodeWithText("6% of it falls", substring = true).assertExists()
    }

    @Test
    fun placeholderUsesListDataUntilHoursArrive() = runComposeUiTest {
        charge(9)
        onNodeWithText("26.9 kWh").assertExists()
        onNodeWithText("3 h 30 min").assertExists()
        onNodeWithText("HOUR BY HOUR").assertDoesNotExist()
    }

    @Test
    fun fetchedHomeChargeShowsHourlyAndPlanBreakdowns() = runComposeUiTest {
        charge(9, Fixtures.state(detail = Fixtures.detail))
        onNodeWithText("HOUR BY HOUR").assertExists()
        onNodeWithText("ON EACH PLAN").assertExists()
        onNodeWithText("EV time of use").assertExists()
    }

    @Test
    fun staleDetailCannotLeakIntoAnotherSession() = runComposeUiTest {
        charge(6, Fixtures.state(detail = Fixtures.detail))
        onNodeWithText("11.2 kWh").assertExists()
        onNodeWithText("HOUR BY HOUR").assertDoesNotExist()
        onNodeWithText("ON EACH PLAN").assertDoesNotExist()
    }

    @Test
    fun receiptIsReadOnlyAndItemizesIdleFees() = runComposeUiTest {
        charge(7)
        onNodeWithText("Idle fees").assertExists()
        onNodeWithText("$1.50").assertExists()
        onNodeWithText("Save").assertDoesNotExist()
    }

    @Test
    fun missedSessionWarnsThatHoursAreEstimated() = runComposeUiTest {
        charge(5)
        onNodeWithText("while the server wasn't listening", substring = true).assertExists()
        onNodeWithText("Measured from the charger", substring = true).assertDoesNotExist()
    }

    @Test
    fun homeRateAllowsOnlyANote() = runComposeUiTest {
        charge(9)
        onNodeWithText("Amount paid").assertDoesNotExist()
        edit("note", "  garage  ")
        tapAndSettle(onNodeWithText("Save"))
        assertEquals(listOf<Triple<Long, Double?, String?>>(Triple(9L, null, "garage")), saved)
    }

    @Test
    fun unpricedSessionAcceptsCommaDecimal() = runComposeUiTest {
        charge(6)
        edit("cost", "7,25")
        tapAndSettle(onNodeWithText("Save"))
        assertEquals(listOf<Triple<Long, Double?, String?>>(Triple(6L, 7.25, null)), saved)
    }

    @Test
    fun invalidAmountBlocksEvenAChangedNote() = runComposeUiTest {
        charge(6)
        edit("note", "visitor")
        edit("cost", "1..2")
        onNodeWithText("Save").assertIsNotEnabled()
    }

    @Test
    fun clearingAnOverrideRestoresCalculatedPricing() = runComposeUiTest {
        charge(4)
        edit("cost", "")
        tapAndSettle(onNodeWithText("Save"))
        assertEquals(listOf<Triple<Long, Double?, String?>>(Triple(4L, null, null)), saved)
    }

    @Test
    fun equivalentAmountDoesNotDirtyTheForm() = runComposeUiTest {
        charge(4)
        edit("cost", "6.5000")
        onNodeWithText("Save").assertIsNotEnabled()
    }

    @Test
    fun freeChargeIsDifferentFromUnknownPrice() = runComposeUiTest {
        charge(6)
        edit("cost", "0")
        tapAndSettle(onNodeWithText("Save"))
        assertEquals(listOf<Triple<Long, Double?, String?>>(Triple(6L, 0.0, null)), saved)
    }

    @Test
    fun savingPreventsDuplicateSubmission() = runComposeUiTest {
        charge(6, loaded.copy(saving = true))
        edit("note", "pending")
        onNodeWithText("Save").assertIsNotEnabled()
    }

    @Test
    fun blankNoteDoesNotEnableSave() = runComposeUiTest {
        charge(9)
        edit("note", "  ")
        onNodeWithText("Save").assertIsNotEnabled()
    }
}
