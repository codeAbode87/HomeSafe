package com.meticulouscreations.homesafe.integration

import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import com.meticulouscreations.homesafe.fakefrigate.FakeFrigateState
import com.meticulouscreations.homesafe.navigation.PackageDeepLink
import com.meticulouscreations.homesafe.navigation.PackageDeepLinks
import com.meticulouscreations.homesafe.navigation.ShellCommands
import kotlin.test.Test

@Suppress("TooManyFunctions") // a test per behaviour
class PackagesJourneyTest {

    private fun AppJourney.packages() {
        signIn.signInAs()
        openDrawerApp("packages")
        awaitTag("packages_today")
    }

    private fun AppJourney.allParcels() {
        packages()
        tapTag("packages_tab_all")
        awaitTag("parcel_p1")
    }

    private fun AppJourney.hose() {
        packages()
        tapTag("parcel_p1")
        awaitTag("parcel_name")
    }

    @Test
    fun todaySeparatesTheTwoIncomingParcels() = runRelayJourney {
        packages()
        awaitTag("parcel_p1")
        awaitNode(hasContentDescription("Garden hose, Out for delivery today", substring = true))
        awaitNode(hasContentDescription("Desk lamp, Shipped", substring = true))
    }

    @Test
    fun emptyHouseholdOffersTrackingInsteadOfAServerError() = runRelayJourney {
        server.relayState.edit { parcels.clear() }
        packages()
        awaitText("Nothing on its way")
        tapTag("packages_add")
        awaitTag("add_tracking")
    }

    @Test
    fun searchMatchesAShopAndClearingRestoresOtherOrders() = runRelayJourney {
        allParcels()
        replaceField("packages_search", "birch")
        awaitTag("parcel_p2")
        awaitGone(hasTestTag("parcel_p1"))
        replaceField("packages_search", "")
        awaitTag("parcel_p1")
    }

    @Test
    fun trackingSearchOpensTheMatchingDelivery() = runRelayJourney {
        allParcels()
        replaceField("packages_search", "EX0000000003")
        tapTag("parcel_p3")
        awaitNode(hasTestTag("parcel_name") and hasText("Coffee beans"))
    }

    @Test
    fun noSearchResultsCanBeCorrectedInPlace() = runRelayJourney {
        allParcels()
        replaceField("packages_search", "missing item")
        awaitText("Nothing matches that.")
        replaceField("packages_search", "lamp")
        awaitTag("parcel_p2")
        awaitGone(hasText("Nothing matches that."))
    }

    @Test
    fun onTheWayExcludesDeliveredOrders() = runRelayJourney {
        allParcels()
        awaitTag("parcel_p3")
        tapText("On the way")
        awaitGone(hasTestTag("parcel_p3"))
        awaitTag("parcel_p2")
    }

    @Test
    fun anOrderCanBePinnedOnTheRelay() = runRelayJourney {
        hose()
        pressCopy("Pin to the top")
        awaitRelay("PATCH", "/packages/p1", "\"pinned\":true")
    }

    @Test
    fun archiveCanBeUndoneOnTheSamePage() = runRelayJourney {
        hose()
        pressCopy("Archive")
        awaitRelay("PATCH", "/packages/p1", "\"archived\":true")
        pressCopy("Unarchive")
        awaitRelay("PATCH", "/packages/p1", "\"archived\":false")
        awaitText("Archive")
    }

    @Test
    fun renameChangesTheTitleAndTheList() = runRelayJourney {
        hose()
        replaceField("parcel_nickname", "Sprinkler")
        pressCopy("Save")
        awaitNode(hasTestTag("parcel_name") and hasText("Sprinkler"))
        tapTag("packages_back")
        awaitNode(hasContentDescription("Sprinkler", substring = true))
    }

    @Test
    fun forgetDeletesJustTheChosenOrder() = runRelayJourney {
        hose()
        pressCopy("Forget")
        awaitRelay("DELETE", "/packages/p1")
        awaitTag("parcel_p2")
        awaitGone(hasTestTag("parcel_p1"))
    }

    @Test
    fun claimIncludesTheTrackingNumberAndBackKeepsTheParcel() = runRelayJourney {
        allParcels()
        tapTag("parcel_p3")
        pressTag("parcel_claim")
        awaitNode(hasTestTag("claim_text") and hasText("EX0000000003", substring = true))
        tapTag("packages_back")
        awaitTag("parcel_name")
        awaitGone(hasTestTag("claim_text"))
    }

    @Test
    fun trackingANewParcelAddsItToTheHousehold() = runRelayJourney {
        packages()
        tapTag("packages_add")
        replaceField("add_tracking", "EX0000000099")
        replaceField("add_nickname", "Paint brush")
        pressTag("add_save")
        awaitRelay("POST", "/packages", "EX0000000099")
        awaitNode(hasContentDescription("Paint brush", substring = true))
        awaitGone(hasTestTag("add_tracking"))
    }

    @Test
    fun cancellingAnAdditionDropsItsDraft() = runRelayJourney {
        allParcels()
        tapTag("packages_add")
        replaceField("add_tracking", "EX0000000077")
        tapTag("packages_back")
        awaitTag("packages_search")
        tapTag("packages_add")
        awaitTag("add_tracking")
        awaitGone(hasText("EX0000000077"))
    }

    @Test
    fun returnsOmitDeliveriesWithoutADeadline() = runRelayJourney {
        packages()
        tapTag("packages_tab_returns")
        awaitText("Nothing to send back")
        awaitGone(hasTestTag("parcel_p3"))
    }

    @Test
    fun insightsSummariseTheHouseholdsShops() = runRelayJourney {
        packages()
        tapTag("packages_tab_insights")
        awaitText("TOP SHOPS")
        awaitText("Cedar Roasters")
    }

    @Test
    fun notificationPreferencesAreSentToTheRelay() = runRelayJourney {
        packages()
        tapTag("packages_setup")
        scrollIntoView(hasTestTag("notify_shipped"))
        tap(hasContentDescription("Something ships"))
        awaitRelay("PUT", "/packages/settings", "shipped")
    }

    @Test
    fun theSearchIsKeptBehindAParcel() = runRelayJourney {
        allParcels()
        replaceField("packages_search", "lamp")
        awaitGone(hasTestTag("parcel_p1"))
        tapTag("parcel_p2")
        awaitTag("parcel_name")
        tapTag("packages_back")
        awaitNode(hasTestTag("packages_search") and hasText("lamp", substring = true))
        awaitGone(hasTestTag("parcel_p1"))
    }

    @Test
    fun aNotificationTappedAsTheSignInFinishesOpensItsParcel() = runRelayJourney {
        signIn.awaitForm()
        signIn.enter(server.baseUrl, FakeFrigateState.ADMIN.username, FakeFrigateState.ADMIN.password)
        signIn.connect()
        // The shell is just up and the sign-in screen still dissolving into it: both are composed.
        awaitUntil("the shell to come up") { ShellCommands.shellUp.value }
        PackageDeepLinks.open(PackageDeepLink("p1"))
        awaitNode(hasTestTag("parcel_name") and hasText("Garden hose"))
        settle()
        awaitTag("packages_app")
        awaitTag("parcel_name")
    }
}
