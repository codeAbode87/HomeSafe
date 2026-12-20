package com.meticulouscreations.homesafe.integration

import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import com.meticulouscreations.homesafe.navigation.ShellCommand
import com.meticulouscreations.homesafe.navigation.ShellCommands
import com.meticulouscreations.homesafe.navigation.TopLevelRoute
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse

class RelayRecoveryJourneyTest {
    @Test
    fun expiredSessionCannotFetchPackages() = runRelayJourney {
        signIn.signInAs()
        server.expireSessions()
        openDrawerApp("packages")
        awaitRelay("GET", "/packages")
        awaitText("Sign in to your server to see your packages.")
        awaitGone(hasTestTag("parcel_p1"))
    }

    @Test
    fun expiredSessionCannotFetchChargingHistory() = runRelayJourney {
        signIn.signInAs()
        server.expireSessions()
        openDrawerApp("charging")
        awaitRelay("GET", "/charging")
        awaitText("Sign in to the server to see what the cars cost to charge.")
        awaitGone(hasTestTag("charging_hero"))
    }

    @Test
    fun aMissingRelayRouteCanBeUpgradedAndRetried() = runRelayJourney {
        signIn.signInAs()
        server.relayState.edit { failures["/charging"] = 404 }
        openDrawerApp("charging")
        awaitText("The relay on the server is older than this app and keeps no charging history yet.")
        server.relayState.edit { failures.clear() }
        tapTag("charging_retry")
        awaitTag("charging_car_car_b")
        awaitGone(hasTestTag("charging_retry"))
    }

    @Test
    fun failedRenameLeavesTheParcelIntactAndCanBeRetried() = runRelayJourney {
        signIn.signInAs()
        openDrawerApp("packages")
        tapTag("parcel_p1")
        server.relayState.edit { failures["/packages/p1"] = 503 }
        replaceField("parcel_nickname", "Garden tools")
        pressCopy("Save")
        awaitRelay("PATCH", "/packages/p1", "Garden tools")
        awaitText("503", substring = true)
        assertEquals("Garden hose", server.relayState.edit { parcels.first().nickname })
        server.relayState.edit { failures.clear() }
        pressCopy("Save")
        awaitNode(hasTestTag("parcel_name") and hasText("Garden tools"))
        assertEquals(2, checkNotNull(server.relay).requests.count { it.method == "PATCH" })
    }

    @Test
    fun aSavedNoteSurvivesClosingChargingAndReloadingTheReceipt() = runRelayJourney {
        signIn.signInAs()
        openDrawerApp("charging")
        tapTag("charging_tab_charges")
        tapTag("charging_charge_100")
        replaceField("charging_charge_note_field", "Adapter returned")
        pressTag("charging_charge_save")
        awaitUntil("the note on the relay") { server.relayState.edit { charges.first().note == "Adapter returned" } }
        ShellCommands.send(ShellCommand.Go(TopLevelRoute.Home))
        awaitGone(hasTestTag("charging_app"))
        openDrawerApp("charging")
        tapTag("charging_tab_charges")
        tapTag("charging_charge_100")
        awaitNode(hasTestTag("charging_charge_note_field") and hasText("Adapter returned"))
        assertEquals(1, checkNotNull(server.relay).requests.count { it.method == "POST" && it.path == "/charging/sessions/100" })
    }

    @Test
    fun walletChartsUseTheLoadedWorkbook() = runRelayJourney {
        seedBudget()
        signIn.signInAs()
        openDrawerApp("finance")
        awaitNode(hasContentDescription("Total assets history"))
        pressCopy("Monthly profit")
        awaitNode(hasContentDescription("Monthly profit history"))
        pressCopy("Debt")
        awaitNode(hasContentDescription("Debt history"))
        assertFalse(exists(hasContentDescription("Total assets history")))
    }
}
