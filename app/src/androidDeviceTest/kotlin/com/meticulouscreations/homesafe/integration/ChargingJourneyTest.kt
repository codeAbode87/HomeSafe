package com.meticulouscreations.homesafe.integration

import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isSelected
import kotlin.test.Test

@Suppress("TooManyFunctions") // a test per behaviour
class ChargingJourneyTest {

    private fun AppJourney.charging() {
        signIn.signInAs()
        openDrawerApp("charging")
        awaitTag("charging_overview")
    }

    private fun AppJourney.charges() {
        charging()
        tapTag("charging_tab_charges")
        awaitTag("charging_charge_100")
    }

    private fun AppJourney.firstCharge() {
        charges()
        tapTag("charging_charge_100")
        awaitTag("charging_charge_note_field")
    }

    @Test
    fun overviewGroupsTheHouseholdByCar() = runRelayJourney {
        charging()
        awaitTag("charging_car_car_a")
        awaitTag("charging_car_car_b")
        awaitText("Blue Hatch", substring = true)
        awaitText("Red Wagon", substring = true)
    }

    @Test
    fun emptyFleetLeavesTheLedgerEmpty() = runRelayJourney {
        server.relayState.edit { charges.clear() }
        charging()
        tapTag("charging_tab_charges")
        awaitText("No charges here yet.")
        awaitGone(hasTestTag("charging_charge_100"))
    }

    @Test
    fun previousMonthHasAWayBackToTheCurrentBill() = runRelayJourney {
        charging()
        tapTag("charging_month_older")
        awaitTag("charging_month_newer")
        awaitGone(hasTestTag("charging_month_older"))
        tapTag("charging_month_newer")
        awaitTag("charging_month_older")
        awaitGone(hasTestTag("charging_month_newer"))
    }

    @Test
    fun homePricingOpensTheProvidersRateComparison() = runRelayJourney {
        charging()
        pressTag("charging_home_card")
        awaitTag("charging_rates")
        awaitTag("charging_prices_tou_demo")
        awaitText("Example Electric Co-op", substring = true)
    }

    @Test
    fun choosingAnotherPlanPostsItsId() = runRelayJourney {
        charging()
        tapTag("charging_tab_rates")
        tapTag("charging_plan_tou_demo")
        awaitRelay("POST", "/charging/plan", "tou_demo")
    }

    @Test
    fun carBreakdownOpensOnlyThatCarsCharges() = runRelayJourney {
        charging()
        pressTag("charging_car_car_b")
        awaitTag("charging_car_total")
        pressTag("charging_car_see_charges")
        awaitNode(hasTestTag("charging_filter_car_car_b") and isSelected())
        awaitTag("charging_charge_200")
        awaitGone(hasTestTag("charging_charge_100"))
    }

    @Test
    fun clearingTheCarFilterKeepsThePlaceFilter() = runRelayJourney {
        charges()
        tapTag("charging_filter_home")
        tapTag("charging_filter_car_car_b")
        awaitText("No charges here yet.")
        tapTag("charging_filter_all_cars")
        awaitTag("charging_charge_100")
        awaitNode(hasTestTag("charging_filter_home") and isSelected())
        awaitGone(hasTestTag("charging_charge_200"))
    }

    @Test
    fun fastChargingShowsTheReceipt() = runRelayJourney {
        charges()
        tapTag("charging_filter_fast")
        tapTag("charging_charge_200")
        awaitText("Tesla's receipt")
        awaitRelay("GET", "/charging/sessions/200")
        awaitGone(hasTestTag("charging_charge_cost_field"))
    }

    @Test
    fun homeChargeBreaksDownMeasuredEnergyByHour() = runRelayJourney {
        firstCharge()
        awaitText("HOUR BY HOUR")
        awaitText("Measured from the charger's volts and amps.")
        awaitText("At the plan's rate for each hour, with tax")
    }

    @Test
    fun savingAnUnpricedChargeRecordsTheAmount() = runRelayJourney {
        server.relayState.edit { charges[0] = charges.first().copy(place = "other", cost = null, costIs = null) }
        firstCharge()
        replaceField("charging_charge_cost_field", "7.25")
        pressTag("charging_charge_save")
        awaitRelay("POST", "/charging/sessions/100", "7.25")
        awaitText("What you typed in")
    }

    @Test
    fun noteSurvivesLeavingAndReopeningTheCharge() = runRelayJourney {
        firstCharge()
        replaceField("charging_charge_note_field", "Loaner cable")
        pressTag("charging_charge_save")
        awaitRelay("POST", "/charging/sessions/100", "Loaner cable")
        tapTag("charging_back")
        tapTag("charging_charge_100")
        awaitNode(hasTestTag("charging_charge_note_field") and hasText("Loaner cable"))
    }

    @Test
    fun refreshPicksUpANewCar() = runRelayJourney {
        charging()
        server.relayState.edit { charges.add(charges.first().copy(id = 300, car = "car_c", name = "Gold Coupe")) }
        tapTag("charging_refresh")
        awaitTag("charging_car_car_c")
        awaitText("Gold Coupe", substring = true)
    }

    @Test
    fun thePlaceFilterIsKeptBehindAReceipt() = runRelayJourney {
        charges()
        tapTag("charging_filter_fast")
        awaitNode(hasTestTag("charging_filter_fast") and isSelected())
        tapTag("charging_charge_200")
        awaitTag("charging_charge_page")
        tapTag("charging_back")
        awaitNode(hasTestTag("charging_filter_fast") and isSelected())
    }

    @Test
    fun askingForACarsChargesShowsAllOfThemWhateverWasFiltered() = runRelayJourney {
        charges()
        tapTag("charging_filter_home")
        awaitGone(hasTestTag("charging_charge_200"))
        tapTag("charging_tab_overview")
        pressTag("charging_car_car_b")
        awaitTag("charging_car_total")
        pressTag("charging_car_see_charges")
        awaitTag("charging_charge_200")
        awaitNode(hasTestTag("charging_filter_all") and isSelected())
    }
}
