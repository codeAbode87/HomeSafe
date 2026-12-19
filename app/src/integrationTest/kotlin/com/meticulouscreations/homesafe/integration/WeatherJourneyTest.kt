package com.meticulouscreations.homesafe.integration

import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.isSelected
import com.meticulouscreations.homesafe.navigation.WeatherDeepLinks
import kotlin.test.Test
import kotlin.test.assertTrue

class WeatherJourneyTest {

    private fun AppJourney.weather() {
        signIn.awaitForm()
        tapTag("sign_in_apps")
        pressTag("drawer_weather")
        awaitTag("weather_welcome")
    }

    @Test
    fun addingACityLeadsToSearchAndBackToWelcome() = runAppJourney {
        weather()
        tapTag("weather_welcome_add")
        awaitTag("weather_places_search")
        awaitTag("weather_use_location")
        tapTag("weather_back")
        awaitTag("weather_welcome")
    }

    @Test
    fun temperaturePreferenceSurvivesClosingWeather() = runAppJourney {
        weather()
        tapTag("weather_settings_button")
        tapTag("weather_units_temperature_0")
        awaitNode(hasTestTag("weather_units_temperature_0") and isSelected())
        tapTag("weather_units_temperature_1")
        awaitNode(hasTestTag("weather_units_temperature_1") and isSelected())
        tapTag("weather_back")
        tapTag("weather_back")
        awaitGone(hasTestTag("weather_app"))
        weather()
        tapTag("weather_settings_button")
        awaitNode(hasTestTag("weather_units_temperature_1") and isSelected())
    }

    @Test
    fun changingDistanceUnitsKeepsTemperatureIndependent() = runAppJourney {
        weather()
        tapTag("weather_settings_button")
        tapTag("weather_units_temperature_0")
        tapTag("weather_units_measures_1")
        awaitNode(hasTestTag("weather_units_measures_1") and isSelected())
        awaitNode(hasTestTag("weather_units_temperature_0") and isSelected())
    }

    @Test
    fun welcomeDoesNotOfferForecastTabsUntilThereIsAPlace() = runAppJourney {
        weather()
        awaitGone(hasTestTag("weather_tab_forecast"))
        awaitGone(hasTestTag("weather_tab_radar"))
        tapTag("weather_places_button")
        awaitTag("weather_places_search")
    }

    @Test
    fun weatherLinkWithoutAPlaceLeavesTheSignInFormIntact() = runAppJourney {
        signIn.awaitForm()
        signIn.enter(server.baseUrl, "observer", "demo")
        WeatherDeepLinks.open()
        awaitTag("weather_welcome")
        settle()
        tapTag("weather_back")
        awaitGone(hasTestTag("weather_app"))
        signIn.awaitForm()
        awaitText("observer")
        assertTrue(server.requests.isEmpty())
    }
}
