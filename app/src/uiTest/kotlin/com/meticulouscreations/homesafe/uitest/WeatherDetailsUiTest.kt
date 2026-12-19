package com.meticulouscreations.homesafe.uitest

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.ComposeUiTest
import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.assertHasClickAction
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.test.v2.runComposeUiTest
import androidx.compose.ui.unit.dp
import com.meticulouscreations.homesafe.domain.platform.LocationAccess
import com.meticulouscreations.homesafe.text.asUiText
import com.meticulouscreations.homesafe.ui.preview.FrigatePreview
import com.meticulouscreations.homesafe.weather.PlaceSearch
import com.meticulouscreations.homesafe.weather.RadarLoad
import com.meticulouscreations.homesafe.weather.WeatherUiState
import com.meticulouscreations.homesafe.weather.domain.Place
import com.meticulouscreations.homesafe.weather.domain.RadarFrame
import com.meticulouscreations.homesafe.weather.domain.RadarSource
import com.meticulouscreations.homesafe.weather.domain.RadarTimeline
import com.meticulouscreations.homesafe.weather.domain.WeatherAlert
import com.meticulouscreations.homesafe.weather.domain.WeatherPreferences
import com.meticulouscreations.homesafe.weather.ui.LocalWeatherShaders
import com.meticulouscreations.homesafe.weather.ui.NoTiles
import com.meticulouscreations.homesafe.weather.ui.WeatherActions
import com.meticulouscreations.homesafe.weather.ui.WeatherAppContent
import com.meticulouscreations.homesafe.weather.ui.WeatherFixtures
import com.meticulouscreations.homesafe.weather.ui.WeatherPage
import com.meticulouscreations.homesafe.weather.ui.WeatherTab
import kotlin.test.Test
import kotlin.test.assertEquals

@OptIn(ExperimentalTestApi::class)
@Suppress("TooManyFunctions") // a test per behaviour
class WeatherDetailsUiTest {

    private val state = WeatherFixtures.state().let { sample ->
        val names = listOf("Cloudfield", "Mistport", "Frostmill")
        sample.copy(places = sample.places.mapIndexed { i, entry -> entry.copy(place = entry.place.copy(name = names[i])) })
    }
    private val saved = state.places[1].place
    private val newCity = Place("snow", "Snowquay", "Example", 12.0, 34.0)
    private val alert = WeatherFixtures.windAdvisory.copy(
        sender = "Cloudfield desk",
        headline = "Wind at the quay",
        description = "Gusts expected",
        instruction = "Secure loose objects",
    )
    private val frames = (-2..1).map {
        RadarFrame(WeatherFixtures.NOW + it * 600L, forecast = it > 0, tileUrl = "https://example.test/$it/{z}/{x}/{y}.png", maxZoom = 8)
    }
    private val selected = mutableListOf<String>()
    private val added = mutableListOf<Place>()
    private val removed = mutableListOf<String>()
    private val moved = mutableListOf<Pair<String, Boolean>>()
    private val queries = mutableListOf<String>()
    private val radarVisible = mutableListOf<Boolean>()
    private var locating = 0

    private fun ComposeUiTest.show(
        data: WeatherUiState = state,
        page: WeatherPage? = WeatherPage.Places,
        tab: WeatherTab = WeatherTab.TODAY,
    ) {
        mainClock.autoAdvance = false
        val actions = WeatherActions(
            onSelect = { selected += it },
            onAdd = { added += it },
            onRemove = { removed += it },
            onMove = { id, up -> moved += id to up },
            onSearch = { queries += it },
            onUseLocation = { locating++ },
            onRadarVisible = { radarVisible += it },
        )
        setContent {
            FrigatePreview {
                CompositionLocalProvider(LocalWeatherShaders provides false) {
                    Box(Modifier.fillMaxSize()) {
                        Box(Modifier.requiredSize(380.dp, 1100.dp)) {
                            WeatherAppContent(data.copy(preferences = WeatherPreferences(stillSky = true)), NoTiles, actions, initialTab = tab, initialPage = page)
                        }
                    }
                }
            }
        }
        settleScreen()
    }

    private fun ComposeUiTest.warning(value: WeatherAlert) =
        show(WeatherFixtures.state(alerts = listOf(value)), WeatherPage.Alert(value.id))

    private fun ComposeUiTest.radar(source: RadarSource = RadarSource.US_MRMS, loop: List<RadarFrame> = frames) =
        show(state.copy(radar = RadarLoad(timeline = RadarTimeline(source, loop))), null, WeatherTab.RADAR)

    private fun ComposeUiTest.scrub(to: Float) {
        onNodeWithContentDescription("Radar time").performSemanticsAction(SemanticsActions.SetProgress) { it(to) }
        settleScreen()
    }

    @Test
    fun editModeProtectsCurrentLocation() = runComposeUiTest {
        show()
        tapAndSettle(onNodeWithText("Edit"))
        onNodeWithContentDescription("Remove Cloudfield").assertDoesNotExist()
        onNodeWithContentDescription("Remove Mistport").assertHasClickAction()
        onNodeWithText("Done").assertExists()
    }

    @Test
    fun firstSavedCityCanOnlyMoveDown() = runComposeUiTest {
        show()
        tapAndSettle(onNodeWithText("Edit"))
        onNodeWithContentDescription("Move Mistport up").assertDoesNotExist()
        tapAndSettle(onNodeWithContentDescription("Move Mistport down"))
        assertEquals(listOf(saved.id to false), moved)
    }

    @Test
    fun lastCityCannotMovePastTheEnd() = runComposeUiTest {
        show()
        tapAndSettle(onNodeWithText("Edit"))
        onNodeWithContentDescription("Move Frostmill down").assertDoesNotExist()
        tapAndSettle(onNodeWithContentDescription("Move Frostmill up"))
        assertEquals(listOf(state.places.last().place.id to true), moved)
    }

    @Test
    fun deleteIsScopedToSavedCity() = runComposeUiTest {
        show()
        tapAndSettle(onNodeWithText("Edit"))
        tapAndSettle(onNodeWithContentDescription("Remove Mistport"))
        assertEquals(listOf(saved.id), removed)
        assertEquals(emptyList(), selected)
    }

    @Test
    fun doneRestoresCitySelection() = runComposeUiTest {
        show()
        tapAndSettle(onNodeWithText("Edit"))
        tapAndSettle(onNodeWithText("Done"))
        onNodeWithContentDescription("Remove Mistport").assertDoesNotExist()
        tapAndSettle(onNodeWithText("Mistport"))
        assertEquals(listOf(saved.id), selected)
        onNodeWithContentDescription("Search for a city").assertDoesNotExist()
    }

    @Test
    fun missingLocationExplainsDeniedAccess() = runComposeUiTest {
        show(state.copy(places = state.places.drop(1), locationAccess = LocationAccess.DENIED))
        onNodeWithText("Location is switched off", substring = true).assertExists()
        tapAndSettle(onNodeWithText("Use my location"))
        assertEquals(1, locating)
    }

    @Test
    fun locatingReplacesThePermissionRequest() = runComposeUiTest {
        show(state.copy(places = state.places.drop(1), locating = true))
        onNodeWithText("Finding where you are…").assertExists()
        onNodeWithText("Use my location").assertDoesNotExist()
    }

    @Test
    fun searchWaitsForTwoCharacters() = runComposeUiTest {
        show(state.copy(search = PlaceSearch("x")))
        onNodeWithText("Edit").assertExists()
        onNodeWithText("Nowhere found", substring = true).assertDoesNotExist()
    }

    @Test
    fun searchingDoesNotFlashAnEmptyResult() = runComposeUiTest {
        show(state.copy(search = PlaceSearch("snow", loading = true)))
        onNodeWithText("Searching…").assertExists()
        onNodeWithText("Nowhere found", substring = true).assertDoesNotExist()
    }

    @Test
    fun emptySearchQuotesTrimmedQuery() = runComposeUiTest {
        show(state.copy(search = PlaceSearch("  unseen  ")))
        onNodeWithText("called \"unseen\"", substring = true).assertExists()
        onNodeWithText("Searching…").assertDoesNotExist()
    }

    @Test
    fun failedSearchKeepsQueryAndOffersClear() = runComposeUiTest {
        show(state.copy(search = PlaceSearch("snow", error = "Offline".asUiText())))
        onNodeWithText("Offline").assertExists()
        tapAndSettle(onNodeWithContentDescription("Clear the search"))
        assertEquals(listOf(""), queries)
    }

    @Test
    fun alreadySavedSearchResultHasACheckmark() = runComposeUiTest {
        show(state.copy(search = PlaceSearch("mist", listOf(saved))))
        onNodeWithContentDescription("Already added").assertExists()
    }

    @Test
    fun addingAResultClearsSearchAndReturns() = runComposeUiTest {
        show(state.copy(search = PlaceSearch("snow", listOf(newCity))))
        tapAndSettle(onNodeWithText("Snowquay"))
        assertEquals(listOf(newCity), added)
        assertEquals(listOf(""), queries)
        onNodeWithContentDescription("Search for a city").assertDoesNotExist()
    }

    @Test
    fun warningShowsIssuerHeadlineAndInstructions() = runComposeUiTest {
        warning(alert)
        onNodeWithText("Issued by Cloudfield desk").assertExists()
        onNodeWithText("Wind at the quay").assertExists()
        onNodeWithText("Gusts expected").assertExists()
        onNodeWithText("Secure loose objects").assertExists()
    }

    @Test
    fun openEndedWarningHasNoFabricatedEnd() = runComposeUiTest {
        warning(alert.copy(endsEpochSeconds = null, sender = ""))
        onNodeWithText("From ", substring = true).assertExists()
        onNodeWithText("Until ", substring = true).assertDoesNotExist()
        onNodeWithText("Issued by", substring = true).assertDoesNotExist()
    }

    @Test
    fun warningWithoutAdviceOmitsInstructionsSection() = runComposeUiTest {
        warning(alert.copy(instruction = ""))
        onNodeWithText("Gusts expected").assertExists()
        onNodeWithText("WHAT TO DO").assertDoesNotExist()
    }

    @Test
    fun radarDefaultsToLatestObservationBeforeFutureFrames() = runComposeUiTest {
        radar()
        onNodeWithText("Latest").assertExists()
        onNodeWithText("FORECAST").assertDoesNotExist()
        val range = onNodeWithContentDescription("Radar time").fetchSemanticsNode().config[SemanticsProperties.ProgressBarRangeInfo]
        assertEquals(2f, range.current)
        assertEquals(0f..3f, range.range)
    }

    @Test
    fun scrubbingForwardLabelsPrediction() = runComposeUiTest {
        radar()
        scrub(3f)
        onNodeWithText("In 10 min").assertExists()
        onNodeWithText("FORECAST").assertExists()
    }

    @Test
    fun scrubbingBeforeTheLoopClampsToOldest() = runComposeUiTest {
        radar()
        scrub(-5f)
        onNodeWithText("20 min ago").assertExists()
        onNodeWithText("FORECAST").assertDoesNotExist()
    }

    @Test
    fun manualScrubStopsPlayback() = runComposeUiTest {
        radar()
        tapAndSettle(onNodeWithContentDescription("Play the radar loop"))
        onNodeWithContentDescription("Pause the radar loop").assertExists()
        scrub(1f)
        onNodeWithContentDescription("Play the radar loop").assertExists()
        onNodeWithText("10 min ago").assertExists()
    }

    @Test
    fun radarSourceChangesAttribution() = runComposeUiTest {
        radar(RadarSource.RAINVIEWER, frames.take(3))
        onNodeWithText("Radar: RainViewer", substring = true).assertExists()
        onNodeWithText("NOAA MRMS", substring = true).assertDoesNotExist()
    }

    @Test
    fun mapDescribesThePlaceAndTime() = runComposeUiTest {
        radar()
        onNodeWithContentDescription("Radar map around Cloudfield at", substring = true).assertExists()
        onNodeWithContentDescription("Zoom in").assertHasClickAction()
        onNodeWithContentDescription("Zoom out").assertHasClickAction()
        onNodeWithContentDescription("Back to this place").assertHasClickAction()
    }

    @Test
    fun radarErrorReplacesLoadingText() = runComposeUiTest {
        show(state.copy(radar = RadarLoad(error = "No frames".asUiText())), null, WeatherTab.RADAR)
        onNodeWithText("No frames").assertExists()
        onNodeWithText("Fetching the radar…").assertDoesNotExist()
    }

    @Test
    fun leavingRadarStopsFrameRequests() = runComposeUiTest {
        radar()
        tapAndSettle(onNodeWithText("Forecast"))
        assertEquals(false, radarVisible.last())
    }

    @Test
    fun aSingleFrameHasNoLoopToPlay() = runComposeUiTest {
        radar(loop = frames.take(1))
        onNodeWithTag("weather_radar_play").assertIsNotEnabled()
        onNodeWithContentDescription("Play the radar loop").assertExists()
        onNodeWithContentDescription("Pause the radar loop").assertDoesNotExist()
    }
}
