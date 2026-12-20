package com.meticulouscreations.homesafe.integration

import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.isEnabled
import com.meticulouscreations.homesafe.data.createWeatherDao
import kotlinx.coroutines.runBlocking
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class LoadedJourneyTest {
    // Room is shared across tests in the one-process nightly. Clear the city even on failure.
    private fun withForecast(block: AppJourney.() -> Unit) = runAppJourney {
        try {
            portland()
            block()
        } finally {
            val dao = createWeatherDao(graph.platformContext)
            runBlocking {
                dao.places().forEach {
                    dao.deletePlace(it.id)
                    dao.deleteReport(it.id)
                }
            }
        }
    }

    private fun AppJourney.portland() {
        seedWeather()
        signIn.awaitForm()
        tapTag("sign_in_apps")
        pressTag("drawer_weather")
        tapTag("weather_welcome_add")
        replaceField("weather_places_search", "Portland")
        pressTag("weather_place_result")
        awaitTag("weather_today")
        awaitText("Portland", substring = true)
    }

    @Test
    fun addingACityLoadsItsForecast() = withForecast {
        tapTag("weather_tab_forecast")
        awaitTag("weather_day_0")
        awaitTag("weather_day_1")
        assertTrue(server.requests.any { it.path == "/v1/forecast" && it.query["latitude"]?.first() == "45.52" })
    }

    private fun AppJourney.budget() {
        seedBudget()
        signIn.signInAs()
        openDrawerApp("finance")
        awaitRelay("GET", "/finance/sheet")
        tapTag("finance_tab_budget")
        awaitTag("finance_budget_headline")
    }

    @Test
    fun budgetOpensTheSelectedPurchase() = runRelayJourney {
        budget()
        revealInList(hasTestTag("finance_budget"), "p-t1", hasTestTag("finance_budget_purchase_t1"))
        pressTag("finance_budget_purchase_t1")
        awaitTag("finance_budget_tag_sheet")
        awaitText("Warehouse Club", substring = true)
    }

    @Test
    fun radarLoopCanBePausedAndResumed() = withForecast {
        tapTag("weather_tab_radar")
        val play = hasTestTag("weather_radar_play") and isEnabled()
        awaitNode(play)
        val paused = hasContentDescription("Play the radar loop")
        val playing = hasContentDescription("Pause the radar loop")
        if (exists(paused)) tapTag("weather_radar_play")
        awaitNode(playing)
        tapTag("weather_radar_play")
        awaitNode(paused)
        tapTag("weather_radar_play")
        awaitNode(playing)
    }

    @Test
    fun placesReturnsToTheLoadedForecast() = withForecast {
        tapTag("weather_tab_forecast")
        awaitTag("weather_day_1")
        tapTag("weather_places_button")
        awaitTag("weather_places_edit")
        tapTag("weather_back")
        awaitTag("weather_day_1")
        awaitText("Portland", substring = true)
    }

    @Test
    fun budgetSettingsReturnToTheSameMonth() = runRelayJourney {
        budget()
        pressTag("finance_budget_settings")
        awaitTag("finance_budget_settings_page")
        tapTag("finance_back")
        awaitTag("finance_budget_headline")
        awaitGone(hasTestTag("finance_budget_settings_page"))
    }

    @Test
    fun merchantSearchFindsTheRefund() = runRelayJourney {
        budget()
        revealInList(hasTestTag("finance_budget"), "list-search", hasTestTag("finance_budget_search"))
        replaceField("finance_budget_search", "luna")
        awaitTag("finance_budget_purchase_t2")
        awaitGone(hasTestTag("finance_budget_purchase_t1"))
        replaceField("finance_budget_search", "")
        awaitTag("finance_budget_purchase_t1")
    }

    @Test
    fun savingAPurchaseNoteWritesOnlyOnce() = runRelayJourney {
        budget()
        revealInList(hasTestTag("finance_budget"), "p-t1", hasTestTag("finance_budget_purchase_t1"))
        pressTag("finance_budget_purchase_t1")
        replaceField("finance_budget_note", "Office supplies")
        pressTag("finance_budget_note_save")
        val path = "/finance/budget/transactions/t1/note"
        awaitRelay("PUT", path, "Office supplies")
        awaitUntil("the stored purchase note") { server.relayState.edit { "Office supplies" in budget.orEmpty() } }
        awaitGone(hasTestTag("finance_budget_note_save"))
        assertEquals(1, checkNotNull(server.relay).requests.count { it.path == path })
    }

    @Test
    fun selectingASecondCityChangesTheForecastRequestAndHeader() = withForecast {
        state.edit {
            weatherResponses["/v1/search"] = """{"results":[{"name":"Seattle","latitude":47.61,"longitude":-122.33}]}"""
        }
        tapTag("weather_places_button")
        replaceField("weather_places_search", "Seattle")
        pressTag("weather_place_result")
        awaitText("Seattle", substring = true)
        awaitTag("weather_today")
        awaitUntil("a forecast for the new coordinates") {
            server.requests.any {
                it.path == "/v1/forecast" && it.query["latitude"] == listOf("47.61") && it.query["longitude"] == listOf("-122.33")
            }
        }
    }
}
