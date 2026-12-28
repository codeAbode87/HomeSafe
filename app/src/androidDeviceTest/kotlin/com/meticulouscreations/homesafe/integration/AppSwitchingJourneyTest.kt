package com.meticulouscreations.homesafe.integration

import androidx.compose.ui.test.hasTestTag
import com.meticulouscreations.homesafe.navigation.ShellCommand
import com.meticulouscreations.homesafe.navigation.ShellCommands
import com.meticulouscreations.homesafe.navigation.TopLevelRoute
import com.meticulouscreations.homesafe.ui.screens.InnerApp
import kotlin.test.Test

class AppSwitchingJourneyTest {
    @Test
    fun aTabShortcutClosesTheAppAndItsNestedPage() = runAppJourney {
        signIn.signInAs()
        openDrawerApp("weather")
        tapTag("weather_settings_button")
        awaitTag("weather_settings")
        ShellCommands.send(ShellCommand.Go(TopLevelRoute.Settings))
        SettingsRobot(this).awaitPage()
        awaitGone(hasTestTag("weather_app"))
    }

    @Test
    fun anAppShortcutReplacesAnOpenApp() = runAppJourney {
        signIn.signInAs()
        openDrawerApp("fitness")
        tapTag("fitness_tab_history")
        awaitTag("fitness_history")
        ShellCommands.send(ShellCommand.Open(InnerApp.WEATHER))
        awaitTag("weather_welcome")
        awaitGone(hasTestTag("fitness_app"))
    }

    @Test
    fun closingWeatherReturnsToFilteredMoments() = runAppJourney {
        signIn.signInAs()
        val feed = MomentsRobot(this)
        feed.open()
        feed.pickCamera("Back Yard")
        feed.awaitMoment("Dog detected")
        openDrawerApp("weather")
        awaitTag("weather_welcome")
        settle()
        tapTag("weather_back")
        awaitGone(hasTestTag("weather_app"))
        shell.awaitSelected(TopLevelRoute.Moments)
        feed.awaitMoment("Dog detected")
        feed.awaitNoMoment("Person in the porch")
    }

    @Test
    fun assistantShortcutTogglesOverAnOpenSettingsPage() = runAppJourney {
        signIn.signInAs()
        val settings = SettingsRobot(this)
        settings.open()
        settings.openServer()
        ShellCommands.send(ShellCommand.Assistant)
        awaitTag("assistant_card")
        ShellCommands.send(ShellCommand.Assistant)
        awaitGone(hasTestTag("assistant_card"))
        awaitText(SettingsRobot.SERVER_PAGE_SUBTITLE)
    }

    @Test
    fun chargingCanRetryWhenTheRelayComesOnline() = runRelayJourney {
        val relay = checkNotNull(server.relay)
        relay.close()
        signIn.signInAs()
        openDrawerApp("charging")
        awaitTag("charging_retry")
        relay.start(relay.port)
        tapTag("charging_retry")
        awaitTag("charging_car_car_a")
        awaitGone(hasTestTag("charging_retry"))
    }

    @Test
    fun losingTheRelayKeepsTheLastBillUntilRefreshSucceeds() = runRelayJourney {
        signIn.signInAs()
        openDrawerApp("charging")
        awaitTag("charging_hero")
        val relay = checkNotNull(server.relay)
        relay.close()
        tapTag("charging_refresh")
        awaitTag("charging_error")
        awaitTag("charging_hero")
        relay.start(relay.port)
        tapTag("charging_error_retry")
        awaitGone(hasTestTag("charging_error"))
        awaitTag("charging_hero")
    }
}
