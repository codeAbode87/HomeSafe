package com.meticulouscreations.homesafe.integration

import androidx.compose.ui.test.hasTestTag
import com.meticulouscreations.homesafe.data.createAtlasDao
import com.meticulouscreations.homesafe.fakefrigate.FakeFrigateState
import com.meticulouscreations.homesafe.fakefrigate.FakeUser
import kotlinx.coroutines.runBlocking
import kotlin.test.Test

class AtlasJourneyTest {

    private fun AppJourney.atlas(user: FakeUser = FakeFrigateState.ADMIN) {
        runBlocking { createAtlasDao(graph.platformContext).clear() }
        signIn.signInAs(user)
        openDrawerApp("atlas")
    }

    private fun AppJourney.places() {
        atlas()
        tapTag("atlas_tab_places")
        awaitTag("atlas_place_row_demo_home")
    }

    @Test
    fun viewerWithoutHistoryAccessGetsNoMap() = runRelayJourney {
        server.relayState.edit { timelineUsers.clear() }
        atlas(FakeFrigateState.VIEWER)
        awaitText("This account can't see the location history")
        awaitGone(hasTestTag("atlas_map"))
    }

    @Test
    fun allowlistedViewerCanReadHistory() = runRelayJourney {
        atlas(FakeFrigateState.VIEWER)
        awaitTag("atlas_map")
        awaitRelay("GET", "/timeline/places")
        tapTag("atlas_tab_places")
        awaitTag("atlas_place_row_demo_work")
    }

    @Test
    fun noHistoryOffersTheSyncPage() = runRelayJourney {
        server.relayState.edit {
            visits.clear()
            moves.clear()
            places.clear()
        }
        atlas()
        pressTag("atlas_empty_action")
        awaitTag("atlas_sync")
        awaitTag("atlas_sync_now")
    }

    @Test
    fun manualSyncSendsARequestAndReturnsToDays() = runRelayJourney {
        atlas()
        tapTag("atlas_tab_days")
        tapTag("atlas_sync_open")
        pressTag("atlas_sync_now")
        awaitRelay("POST", "/timeline/sync")
        tapTag("atlas_back")
        awaitTag("atlas_days")
    }

    @Test
    fun placeSearchNarrowsVisitsToTheCafe() = runRelayJourney {
        places()
        replaceField("atlas_places_search", "birch")
        awaitTag("atlas_place_row_demo_cafe")
        awaitGone(hasTestTag("atlas_place_row_demo_home"))
    }

    @Test
    fun clearingAnUnmatchedSearchRestoresTheList() = runRelayJourney {
        places()
        replaceField("atlas_places_search", "missing")
        awaitText("No places match")
        tapTag("atlas_places_search_clear")
        awaitTag("atlas_place_row_demo_home")
    }

    @Test
    fun placeDetailsContainTheVisitHistory() = runRelayJourney {
        places()
        tapTag("atlas_place_row_demo_home")
        awaitTag("atlas_place_open_in_maps")
        awaitText("LATEST VISITS")
        awaitText("Exampleton, XX")
    }

    @Test
    fun dailyCommutingDoesNotCountAsATripAway() = runRelayJourney {
        atlas()
        tapTag("atlas_tab_trips")
        awaitText("No trips away from home on record yet")
        awaitText("Where you've lived", substring = true)
    }

    @Test
    fun patternsOpenTheLongestDayAndReturnToTheBreakdown() = runRelayJourney {
        atlas()
        tapTag("atlas_tab_patterns")
        pressCopy("Longest day on the road")
        awaitTag("atlas_day_play")
        awaitTag("atlas_day_ribbon")
        tapTag("atlas_back")
        awaitText("YOUR USUAL WEEK")
    }

    @Test
    fun mapShowsNavigationControlsAfterDownloadingHistory() = runRelayJourney {
        atlas()
        awaitTag("atlas_map_zoom_in")
        tapTag("atlas_map_zoom_in")
        awaitTag("atlas_map_zoom_out")
        awaitText("on the ground")
        awaitRelay("GET", "/timeline")
    }

    @Test
    fun theSearchIsKeptBehindAPlace() = runRelayJourney {
        places()
        replaceField("atlas_places_search", "birch")
        awaitGone(hasTestTag("atlas_place_row_demo_home"))
        tapTag("atlas_place_row_demo_cafe")
        awaitTag("atlas_place")
        tapTag("atlas_back")
        awaitTag("atlas_place_row_demo_cafe")
        awaitGone(hasTestTag("atlas_place_row_demo_home"))
    }
}
