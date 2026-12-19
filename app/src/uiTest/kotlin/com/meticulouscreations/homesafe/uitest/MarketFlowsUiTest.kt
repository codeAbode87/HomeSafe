package com.meticulouscreations.homesafe.uitest

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.ComposeUiTest
import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.assertHasClickAction
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.v2.runComposeUiTest
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.LifecycleRegistry
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.meticulouscreations.homesafe.finance.FinanceUiState
import com.meticulouscreations.homesafe.finance.domain.ChartRange
import com.meticulouscreations.homesafe.finance.domain.InstrumentKind
import com.meticulouscreations.homesafe.finance.domain.MarketCatalog
import com.meticulouscreations.homesafe.finance.domain.Position
import com.meticulouscreations.homesafe.finance.domain.WatchedSymbol
import com.meticulouscreations.homesafe.finance.ui.FinanceFixtures
import com.meticulouscreations.homesafe.finance.ui.FinanceStage
import com.meticulouscreations.homesafe.finance.ui.MarketsScreen
import com.meticulouscreations.homesafe.text.asUiText
import kotlin.test.Test
import kotlin.test.assertEquals

@OptIn(ExperimentalTestApi::class)
@Suppress("TooManyFunctions") // a test per behaviour
class MarketFlowsUiTest {

    private val state = FinanceFixtures.state.copy(finance = null, watched = emptyList())
    private val sample = WatchedSymbol("QZXQ", "Example Mill", InstrumentKind.EQUITY, 100L)
    private val other = sample.copy(symbol = "VXYZ", name = "Sample Press")
    private val requested = mutableListOf<Pair<String, ChartRange>>()
    private val opened = mutableListOf<String>()
    private var adds = 0

    private fun ComposeUiTest.show(data: FinanceUiState = state, height: Int = 3800) {
        mainClock.autoAdvance = false
        // The minute refresh waits for STARTED. Keep the initial range request deterministic.
        val owner = object : LifecycleOwner {
            override val lifecycle = LifecycleRegistry.createUnsafe(this).apply { currentState = Lifecycle.State.CREATED }
        }
        setContent {
            FinanceStage {
                CompositionLocalProvider(LocalLifecycleOwner provides owner) {
                    Box(Modifier.fillMaxSize()) {
                        Box(Modifier.requiredSize(420.dp, height.dp)) {
                            MarketsScreen(
                                data,
                                rememberLazyListState(),
                                PaddingValues(),
                                onRequestHistory = { symbol, range -> requested += symbol to range },
                                onAddSymbol = { adds++ },
                                onOpenQuote = { opened += it },
                            )
                        }
                    }
                }
            }
        }
        settleScreen()
    }

    @Test
    fun initialChartRequestsTodaysBenchmark() = runComposeUiTest {
        show(height = 1200)
        assertEquals(MarketCatalog.SP500.symbol to ChartRange.DAY, requested.first())
    }

    @Test
    fun rangeChangeFetchesHistoryForCurrentIndex() = runComposeUiTest {
        show(height = 1200)
        tapAndSettle(onNodeWithText("YTD"))
        assertEquals(MarketCatalog.SP500.symbol to ChartRange.YEAR_TO_DATE, requested.last())
    }

    @Test
    fun switchingIndexKeepsSelectedRange() = runComposeUiTest {
        show(height = 1200)
        tapAndSettle(onNodeWithText("1W"))
        val index = MarketCatalog.indices.single { it.symbol == "^DJI" }
        tapAndSettle(onNodeWithTag("finance_index_${index.symbol}"))
        assertEquals(listOf(index.symbol to ChartRange.WEEK), requested.filter { it.first == index.symbol && it.second != ChartRange.MAX })
        assertEquals(emptyList(), opened)
    }

    @Test
    fun chartExposesRangeToScreenReader() = runComposeUiTest {
        show(height = 1200)
        onNodeWithContentDescription("chart, Today", substring = true).assertExists()
    }

    @Test
    fun watchlistAddRequestsSymbolPicker() = runComposeUiTest {
        show()
        tapAndSettle(onNodeWithText("Add"))
        assertEquals(1, adds)
    }

    @Test
    fun suggestionsAreIdentifiedAsExamples() = runComposeUiTest {
        show()
        onNodeWithText("A few to start with", substring = true).assertExists()
        onNodeWithText("Most held").assertDoesNotExist()
    }

    @Test
    fun oneLocalTickerNeedsNoSortingControls() = runComposeUiTest {
        show(state.copy(watched = listOf(sample)))
        onNodeWithText("Added here, on this device").assertExists()
        onNodeWithText("Biggest moves").assertDoesNotExist()
    }

    @Test
    fun unpricedWatchEntryUsesSavedNameAndOpensBySymbol() = runComposeUiTest {
        show(state.copy(watched = listOf(sample)))
        tapAndSettle(onNodeWithText("Example Mill"))
        assertEquals(listOf(sample.symbol), opened)
    }

    @Test
    fun sheetAndDeviceEntriesExplainTheirOrigins() = runComposeUiTest {
        show(state.copy(finance = FinanceFixtures.finance.copy(watchlist = listOf(other.symbol)), watched = listOf(sample)))
        onNodeWithText("Tickers marked", substring = true).assertExists()
        onNodeWithText("In sheet").assertExists()
    }

    @Test
    fun sameTickerOnSheetAndDeviceHasOnlyOneRow() = runComposeUiTest {
        show(state.copy(finance = FinanceFixtures.finance.copy(watchlist = listOf(sample.symbol)), watched = listOf(sample)))
        onAllNodesWithText(sample.symbol).assertCountEquals(1)
        onNodeWithText("Your order").assertDoesNotExist()
    }

    @Test
    fun positionsEnableHoldingSortEvenBeforePricing() = runComposeUiTest {
        show(state.copy(watched = listOf(sample.copy(position = Position(2.0)), other)))
        onNodeWithText("Most held").assertHasClickAction()
        onNodeWithText("YOUR HOLDINGS").assertDoesNotExist()
    }

    @Test
    fun valuedPositionShowsGainWhenBasisKnown() = runComposeUiTest {
        val quote = state.quotes.values.first().copy(symbol = sample.symbol, price = 80.0)
        show(state.copy(watched = listOf(sample.copy(position = Position(2.0, 60.0))), quotes = state.quotes + (sample.symbol to quote)))
        onNodeWithText("YOUR HOLDINGS").assertExists()
        onNodeWithText("since you bought", substring = true).assertExists()
    }

    @Test
    fun quoteFailurePreservesWatchlistAndExplainsDelay() = runComposeUiTest {
        show(state.copy(quotesError = "Offline".asUiText(), watched = listOf(sample)))
        onNodeWithText("Couldn't refresh: Offline", substring = true).assertExists()
        onNodeWithText("Example Mill").assertHasClickAction()
    }
}
