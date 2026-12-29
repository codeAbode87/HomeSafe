package com.meticulouscreations.homesafe.integration

import androidx.compose.ui.test.hasTestTag
import com.meticulouscreations.homesafe.navigation.ShellCommand
import com.meticulouscreations.homesafe.navigation.ShellCommands
import com.meticulouscreations.homesafe.navigation.TopLevelRoute
import com.meticulouscreations.homesafe.ui.screens.InnerApp
import org.junit.runner.RunWith
import org.junit.runners.Parameterized
import kotlin.test.Test
import kotlin.test.assertEquals

/** Direction matters. A shortcut must remove the first app, including any nested page,
 * and returning to the shell must not uncover it or start a second session. */
@RunWith(Parameterized::class)
class AppReplacementJourneyTest(private val from: InnerApp, private val to: InnerApp) {
    companion object {
        @JvmStatic
        @Parameterized.Parameters(name = "{0} to {1}")
        fun switches() = InnerApp.entries.flatMap { from ->
            InnerApp.entries.filterNot { it == from }.map { to -> arrayOf(from, to) }
        }
    }

    @Test
    fun switchingFromADetailOpensTheNewDestinationAndDropsTheOldStack() = runRelayJourney {
        signIn.signInAs()
        openDrawerApp(from.name.lowercase())
        val detail = when (from) {
            InnerApp.FINANCE -> "finance_chart_settings" to "chart_settings_preview"
            InnerApp.WEATHER -> "weather_settings_button" to "weather_settings"
            InnerApp.FITNESS -> "fitness_tab_history" to "fitness_history"
            InnerApp.PACKAGES -> "parcel_p1" to "parcel_name"
            InnerApp.ATLAS -> "atlas_tab_places" to "atlas_places_search"
            InnerApp.CHARGING -> "charging_tab_rates" to "charging_rates"
        }
        tapTag(detail.first)
        awaitTag(detail.second)
        ShellCommands.send(ShellCommand.Open(to))
        awaitTag(
            when (to) {
                InnerApp.FINANCE -> "finance_tab_wallet"
                InnerApp.WEATHER -> "weather_welcome"
                InnerApp.FITNESS -> "fitness_today"
                InnerApp.PACKAGES -> "parcel_p1"
                InnerApp.ATLAS -> "atlas_map"
                InnerApp.CHARGING -> "charging_hero"
            },
        )
        awaitGone(hasTestTag(detail.second))
        awaitGone(hasTestTag("${from.name.lowercase()}_app"))
        ShellCommands.send(ShellCommand.Go(TopLevelRoute.Home))
        awaitGone(hasTestTag("${to.name.lowercase()}_app"))
        shell.awaitSelected(TopLevelRoute.Home)
        shell.awaitCameraCard("back_yard", "Back Yard")
        assertEquals(1, server.requests.count { it.path == "/api/login" })
    }
}
