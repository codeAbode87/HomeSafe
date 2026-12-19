package com.meticulouscreations.homesafe.uitest

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.ComposeUiTest
import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.assertHasClickAction
import androidx.compose.ui.test.assertIsOn
import androidx.compose.ui.test.hasAnyDescendant
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isSelectable
import androidx.compose.ui.test.isSelected
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.test.v2.runComposeUiTest
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.unit.dp
import com.meticulouscreations.homesafe.ui.preview.FrigatePreview
import com.meticulouscreations.homesafe.weather.domain.WeatherPreferences
import com.meticulouscreations.homesafe.weather.ski.SkiUiState
import com.meticulouscreations.homesafe.weather.ski.domain.SkiOpenState
import com.meticulouscreations.homesafe.weather.ski.domain.SkiOrigin
import com.meticulouscreations.homesafe.weather.ski.domain.SkiPass
import com.meticulouscreations.homesafe.weather.ski.domain.SkiResortRef
import com.meticulouscreations.homesafe.weather.ski.ui.SkiActions
import com.meticulouscreations.homesafe.weather.ski.ui.SkiFixtures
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
class SkiPlannerUiTest {

    private val sample = SkiFixtures.state()
    private val ref = sample.plan.resorts.first()
    private val region = sample.regions.keys.first()
    private val plan = sample.plan.copy(tripDays = 2, lodgingPerNight = 120, drivingCentsPerMile = 25)
    private val active = mutableListOf<Boolean>()
    private val opened = mutableListOf<SkiResortRef>()
    private val planning = mutableListOf<SkiResortRef>()
    private val regions = mutableListOf<String>()
    private val follows = mutableListOf<Pair<SkiResortRef, Boolean>>()
    private val watches = mutableListOf<Pair<String, Boolean>>()
    private val party = mutableListOf<Pair<Int, Int>>()
    private val trips = mutableListOf<Triple<Int, Int, Int>>()
    private val passes = mutableListOf<Pair<SkiPass, Boolean>>()
    private val origins = mutableListOf<SkiOrigin>()
    private val prices = mutableListOf<Pair<String, Int?>>()
    private val parking = mutableListOf<Pair<String, Int?>>()
    private val days = mutableListOf<Int>()

    private fun ComposeUiTest.show(data: SkiUiState = sample, page: WeatherPage? = null, width: Int = 400) {
        mainClock.autoAdvance = false
        val actions = SkiActions(
            onActive = { active += it }, onOpenResort = { opened += it }, onPlanTrip = { planning += it },
            onOpenRegion = { regions += it }, onFollow = { resort, follow -> follows += resort to follow },
            onFollowRegion = { slug, follow -> watches += slug to follow }, onParty = { a, c -> party += a to c },
            onTrip = { d, l, c -> trips += Triple(d, l, c) }, onPass = { pass, held -> passes += pass to held },
            onOrigin = { origins += it }, onPickDay = { days += it },
            onOwnPrice = { slug, cost -> prices += slug to cost }, onOwnParking = { slug, cost -> parking += slug to cost },
        )
        val weather = WeatherFixtures.state().copy(preferences = WeatherPreferences(stillSky = true))
        setContent {
            FrigatePreview {
                CompositionLocalProvider(LocalWeatherShaders provides false) {
                    Box(Modifier.fillMaxSize()) {
                        Box(Modifier.requiredSize(width.dp, 3000.dp)) {
                            WeatherAppContent(
                                weather,
                                NoTiles,
                                WeatherActions(),
                                initialTab = WeatherTab.SKI,
                                initialPage = page,
                                ski = data,
                                skiActions = actions,
                            )
                        }
                    }
                }
            }
        }
        settleScreen()
    }

    private fun ComposeUiTest.setup(data: SkiUiState = sample.copy(plan = plan)) = show(data, WeatherPage.SkiSetup)

    private fun ComposeUiTest.button(label: String) = onNode(hasClickAction() and hasAnyDescendant(hasContentDescription(label)))

    private fun ComposeUiTest.edit(tag: String, text: String) {
        onNodeWithTag(tag).performSemanticsAction(SemanticsActions.SetText) { it(AnnotatedString(text)) }
        settleScreen()
    }

    @Test
    fun emptyBoardSuggestsFindingResorts() = runComposeUiTest {
        show(sample.copy(plan = plan.copy(resorts = emptyList(), regions = emptyList())))
        onNodeWithText("Pick your mountains").assertExists()
        onNodeWithText("Find more resorts").assertHasClickAction()
    }

    @Test
    fun unreadReportsShowLoadingInsteadOfClosure() = runComposeUiTest {
        show(sample.copy(entries = emptyMap()))
        onNodeWithText("Asking the mountain…").assertExists()
        onNodeWithText("Nothing you follow is open", substring = true).assertDoesNotExist()
    }

    @Test
    fun closedMountainsExplainTheNextOpening() = runComposeUiTest {
        val closed = sample.entries.mapValues { (_, e) -> e.copy(news = null, report = e.report?.copy(state = SkiOpenState.CLOSED, openingEpochDay = SkiFixtures.TODAY + 40)) }
        show(sample.copy(entries = closed))
        onNodeWithText("Nothing you follow is open", substring = true).assertExists()
        onNodeWithText("is the first to open", substring = true).assertExists()
    }

    @Test
    fun noOriginExplainsWhyDriveTimesAreMissing() = runComposeUiTest {
        show(sample.copy(hasStart = false))
        onNodeWithText("Set your home in the app", substring = true).assertExists()
    }

    @Test
    fun switchingAwaySuspendsSkiUpdates() = runComposeUiTest {
        show()
        assertEquals(true, active.last())
        tapAndSettle(onNodeWithText("Forecast"))
        assertEquals(false, active.last())
    }

    @Test
    fun findButtonOpensRegionBrowser() = runComposeUiTest {
        show()
        tapAndSettle(button("Find resorts"))
        onNodeWithText("Find resorts").assertExists()
        onNodeWithText("NEAR YOU").assertExists()
    }

    @Test
    fun tripSetupOpensFromTheBoard() = runComposeUiTest {
        show()
        tapAndSettle(button("Trip setup"))
        onNodeWithText("Adults").assertExists()
        onNodeWithText("Lodging a night").assertExists()
    }

    @Test
    fun bestBetRequestsTheSameResortForTripAndReport() = runComposeUiTest {
        show()
        tapAndSettle(onNodeWithText("BEST BET FOR", substring = true))
        assertEquals(1, opened.size)
        assertEquals(opened, planning)
        onNodeWithText("Following").assertHasClickAction()
    }

    @Test
    fun wideDayStripExposesSelectedDateAndSnow() = runComposeUiTest {
        show(width = 960)
        onNode(isSelected() and hasContentDescription("of snow", substring = true)).assertHasClickAction()
    }

    @Test
    fun pickingTomorrowSendsItsCalendarDay() = runComposeUiTest {
        show(width = 960)
        tapAndSettle(onNode(hasText("Wed") and isSelectable() and hasContentDescription("Jan 7", substring = true)))
        assertEquals(listOf(SkiFixtures.TODAY + 1), days)
    }

    @Test
    fun regionWithoutReportsRequestsThem() = runComposeUiTest {
        show(sample.copy(regions = emptyMap()), WeatherPage.SkiRegion(region))
        assertEquals(listOf(region), regions)
        onNodeWithText("Asking the mountain…").assertExists()
    }

    @Test
    fun watchRegionUsesSlug() = runComposeUiTest {
        show(sample.copy(plan = plan.copy(regions = emptyList())), WeatherPage.SkiRegion(region))
        tapAndSettle(onNodeWithText("Watch region"))
        assertEquals(listOf(region to true), watches)
    }

    @Test
    fun stopWatchingDoesNotUnfollowResorts() = runComposeUiTest {
        show(sample.copy(plan = plan.copy(regions = listOf(region))), WeatherPage.SkiRegion(region))
        tapAndSettle(onNodeWithText("Watching"))
        assertEquals(listOf(region to false), watches)
        assertEquals(emptyList(), follows)
    }

    @Test
    fun regionRowOpensItsOwnReport() = runComposeUiTest {
        show(page = WeatherPage.SkiRegion(region))
        tapAndSettle(onNodeWithText(ref.name))
        assertEquals(listOf(ref), opened)
    }

    @Test
    fun followFromUnlistedResortDetail() = runComposeUiTest {
        show(sample.copy(plan = plan.copy(resorts = emptyList())), WeatherPage.SkiResort(ref))
        tapAndSettle(onNodeWithText("Follow"))
        assertEquals(listOf(ref to true), follows)
    }

    @Test
    fun unfollowPreservesOpenResort() = runComposeUiTest {
        show(page = WeatherPage.SkiResort(ref))
        tapAndSettle(onNodeWithText("Following"))
        assertEquals(listOf(ref to false), follows)
        onNodeWithText("What you pay a day, each").assertExists()
    }

    @Test
    fun customPriceIsScopedToTheResort() = runComposeUiTest {
        show(page = WeatherPage.SkiResort(ref))
        edit("ski_own_price", "85")
        assertEquals(listOf<Pair<String, Int?>>(ref.slug to 85), prices)
    }

    @Test
    fun parkingCanBeExplicitlyFree() = runComposeUiTest {
        show(page = WeatherPage.SkiResort(ref))
        edit("ski_own_parking", "0")
        assertEquals(listOf<Pair<String, Int?>>(ref.slug to 0), parking)
    }

    @Test
    fun partyStepperPreservesChildCount() = runComposeUiTest {
        setup()
        onNodeWithContentDescription("Adults: 2").assertExists()
        tapAndSettle(button("More Adults"))
        assertEquals(listOf(3 to 1), party)
    }

    @Test
    fun lastChildCanBeRemoved() = runComposeUiTest {
        setup()
        tapAndSettle(button("Fewer Children"))
        assertEquals(listOf(2 to 0), party)
    }

    @Test
    fun tripLengthPreservesCosts() = runComposeUiTest {
        setup()
        tapAndSettle(button("More Days on the mountain"))
        assertEquals(listOf(Triple(3, 120, 25)), trips)
    }

    @Test
    fun clearingLodgingRemovesNightlyCost() = runComposeUiTest {
        setup()
        edit("ski_lodging", "")
        assertEquals(listOf(Triple(2, 0, 25)), trips)
    }

    @Test
    fun drivingCostAcceptsOnlyFourDigits() = runComposeUiTest {
        setup()
        edit("ski_driving", "2x3456")
        assertEquals(listOf(Triple(2, 120, 2345)), trips)
    }

    @Test
    fun heldPassCanBeRemoved() = runComposeUiTest {
        setup()
        onNodeWithText("Epic Pass").assertIsOn()
        tapAndSettle(onNodeWithText("Epic Pass"))
        assertEquals(listOf(SkiPass.EPIC to false), passes)
    }

    @Test
    fun choosingLocationRequestsHere() = runComposeUiTest {
        setup()
        tapAndSettle(onNodeWithText("Where I am now"))
        assertEquals(listOf(SkiOrigin.HERE), origins)
    }

    @Test
    fun deviceWithoutLocationExplainsFallbackCity() = runComposeUiTest {
        setup(sample.copy(canLocate = false, startCity = "Cloudfield"))
        onNodeWithText("Where I am now").assertDoesNotExist()
        onNodeWithText("drives start from Cloudfield", substring = true).assertExists()
    }

    @Test
    fun unreadableSiteIdentifiesAffectedMountain() = runComposeUiTest {
        setup(sample.copy(siteTrouble = mapOf(ref.slug to SkiFixtures.NOW)))
        onNodeWithText("own sites have stopped", substring = true).assertExists()
        onNodeWithText(ref.name + ", since", substring = true).assertExists()
    }
}
