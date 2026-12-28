package com.meticulouscreations.homesafe.integration

import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isSelected
import com.meticulouscreations.homesafe.navigation.DoorDeepLink
import com.meticulouscreations.homesafe.navigation.DoorDeepLinks
import com.meticulouscreations.homesafe.navigation.MomentDeepLink
import com.meticulouscreations.homesafe.navigation.MomentDeepLinks
import com.meticulouscreations.homesafe.navigation.TopLevelRoute
import kotlin.test.Test

class ShellNavigationJourneyTest {

    private fun AppJourney.arrange() {
        signIn.signInAs()
        shell.awaitCameraCard("back_yard", "Back Yard")
        tapText("Tailscale")
        tapText("Arrange cameras")
        awaitTag("home_arrange_done")
    }

    private fun AppJourney.settings(): SettingsRobot {
        signIn.signInAs()
        return SettingsRobot(this).also { it.open() }
    }

    private fun AppJourney.animals(): MomentsRobot {
        signIn.signInAs()
        return MomentsRobot(this).apply {
            open()
            awaitMoment("Person in the porch")
            pickType("Animals")
            awaitMoment("Dog detected")
            awaitNoMoment("Person in the porch")
        }
    }

    private fun AppJourney.openEvent(label: String) {
        val event = state.edit { events.first { it.label == label } }
        MomentDeepLinks.open(MomentDeepLink(event.id, event.camera, event.startTime))
    }

    @Test
    fun finishingArrangementRestoresTheCameraCards() = runAppJourney {
        arrange()
        awaitText("Hold a camera to drag it", substring = true)
        tapTag("home_arrange_done")
        shell.awaitSelected(TopLevelRoute.Home)
        awaitGone(hasTestTag("camera_frame_button"))
    }

    @Test
    fun framingReturnsToArrangementBeforeHome() = runAppJourney {
        arrange()
        SettingsRobot(this).pressFirst(hasTestTag("camera_frame_button"))
        awaitText("Straighten")
        tapTag("camera_frame_done")
        awaitTag("home_arrange_done")
        awaitGone(hasTestTag("camera_frame_done"))
    }

    @Test
    fun settingsBadgeShowsVersionWithoutCameraActions() = runAppJourney {
        settings()
        tapText("Tailscale")
        awaitText("Version ", substring = true)
        awaitGone(hasText("Arrange cameras"))
    }

    @Test
    fun switchingMapProviderChangesTheSelection() = runAppJourney {
        settings()
        pressCopy("Maps")
        pressTag("settings_maps_google")
        awaitNode(hasTestTag("settings_maps_google") and isSelected())
        pressTag("settings_maps_open_street_map")
        awaitNode(hasTestTag("settings_maps_open_street_map") and isSelected())
    }

    @Test
    fun switchingTabsKeepsTheTypeSelection() = runAppJourney {
        val feed = animals()
        shell.openTab(TopLevelRoute.Settings)
        shell.openTab(TopLevelRoute.Moments)
        feed.awaitMoment("Dog detected")
        feed.awaitNoMoment("Person in the porch")
        awaitText("Animals")
    }

    @Test
    fun aMomentNotificationOpensTheRightCameraFromSettings() = runAppJourney {
        settings()
        openEvent("dog")
        CameraRobot(this).awaitOpen("Back Yard")
        awaitText("GO LIVE")
    }

    @Test
    fun doorNotificationOpensTheSensorPage() = runAppJourney {
        signIn.signInAs()
        DoorDeepLinks.open(DoorDeepLink())
        awaitText("Door sensors and their alerts")
        awaitText("Couldn't load the doors", substring = true)
    }
}
