package com.meticulouscreations.homesafe.integration

import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.performTextReplacement
import com.meticulouscreations.homesafe.navigation.TopLevelRoute
import kotlin.test.Test

class FinanceJourneyTest {

    private fun AppJourney.finance() {
        signIn.signInAs()
        openDrawerApp("finance")
        awaitText("Update the server's relay")
    }

    @Test
    fun oldRelayOffersToRetryTheWallet() = runRelayJourney {
        finance()
        val relay = checkNotNull(server.relay)
        val reads = relay.requests.count { it.path == "/finance/sheet" }
        tapText("Try again")
        awaitUntil("another sheet request") { relay.requests.count { it.path == "/finance/sheet" } > reads }
    }

    @Test
    fun glossaryIsUsableWithoutSheetData() = runRelayJourney {
        finance()
        tapTag("finance_glossary")
        awaitText("Every term in this app", substring = true)
        awaitSingle(hasContentDescription("Search terms")).performTextReplacement("nonexistentterm")
        awaitText("Nothing matches “nonexistentterm”.")
    }

    @Test
    fun chartsCanBeConfiguredBeforeTheWalletLoads() = runRelayJourney {
        finance()
        tapTag("finance_chart_settings")
        awaitTag("chart_settings_preview")
        awaitTag("chart_shader_glow")
        tapTag("finance_back")
        awaitText("Update the server's relay")
    }

    @Test
    fun theCameraShortcutExitsFromInsideTheGlossary() = runRelayJourney {
        finance()
        tapTag("finance_glossary")
        tapTag("finance_pill_cameras")
        shell.awaitSelected(TopLevelRoute.Home)
        awaitGone(hasTestTag("finance_app"))
    }

    @Test
    fun budgetFailureIsSeparateFromTheWalletFailure() = runRelayJourney {
        finance()
        tapTag("finance_tab_budget")
        awaitText("The server needs an update")
        tapTag("finance_tab_wallet")
        awaitText("Update the server's relay")
    }
}
