package com.meticulouscreations.homesafe.integration

import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import com.meticulouscreations.homesafe.navigation.MomentDeepLink
import com.meticulouscreations.homesafe.navigation.MomentDeepLinks
import com.meticulouscreations.homesafe.navigation.PackageDeepLink
import com.meticulouscreations.homesafe.navigation.PackageDeepLinks
import com.meticulouscreations.homesafe.navigation.ShellCommand
import com.meticulouscreations.homesafe.navigation.ShellCommands
import com.meticulouscreations.homesafe.navigation.TopLevelRoute
import com.meticulouscreations.homesafe.ui.screens.InnerApp
import org.junit.runner.RunWith
import org.junit.runners.Parameterized
import kotlin.test.Test

/** Each app owns its own Back stack. Exercise the hand-off while it is above the shell. */
@RunWith(Parameterized::class)
class AppHandoffJourneyTest(private val app: InnerApp) {
    companion object {
        @JvmStatic
        @Parameterized.Parameters(name = "{0}")
        fun apps() = InnerApp.entries.toList()
    }

    private val appName = app.name.lowercase()

    private fun AppJourney.openQuickly() {
        tapTag("bottom_nav_apps")
        awaitTag("quick_app_switcher")
        tapTag("quick_app_$appName")
        awaitTag("${appName}_app")
        awaitGone(hasTestTag("quick_app_switcher"))
        settle()
    }

    @Test
    fun homeShortcutRestoresCameraList() = runRelayJourney {
        signIn.signInAs()
        shell.openTab(TopLevelRoute.Settings)
        openQuickly()
        ShellCommands.send(ShellCommand.Go(TopLevelRoute.Home))
        awaitGone(hasTestTag("${appName}_app"))
        shell.awaitSelected(TopLevelRoute.Home)
        shell.awaitCameraCard("driveway", "Driveway")
    }

    @Test
    fun settingsShortcutExposesServerControls() = runRelayJourney {
        signIn.signInAs()
        openQuickly()
        ShellCommands.send(ShellCommand.Go(TopLevelRoute.Settings))
        awaitGone(hasTestTag("${appName}_app"))
        SettingsRobot(this).awaitPage()
        shell.awaitSelected(TopLevelRoute.Settings)
        awaitTag("settings_maps")
    }

    @Test
    fun momentsShortcutRestoresFilterAndResults() = runRelayJourney {
        signIn.signInAs()
        val feed = MomentsRobot(this)
        feed.open()
        feed.pickCamera("Back Yard")
        feed.awaitMoment("Dog detected")
        openQuickly()
        ShellCommands.send(ShellCommand.Go(TopLevelRoute.Moments))
        awaitGone(hasTestTag("${appName}_app"))
        shell.awaitSelected(TopLevelRoute.Moments)
        feed.awaitMoment("Dog detected")
        feed.awaitNoMoment("Person in the porch")
    }

    @Test
    fun deliveryAlertOpensTheNamedParcel() = runRelayJourney {
        signIn.signInAs()
        openQuickly()
        PackageDeepLinks.open(PackageDeepLink("p2"))
        awaitNode(hasTestTag("parcel_name") and hasText("Desk lamp"))
        tapTag("packages_back")
        awaitGone(hasTestTag("parcel_name"))
        awaitTag("packages_today")
    }

    @Test
    fun cameraAlertOpensRecordedActivity() = runRelayJourney {
        signIn.signInAs()
        openQuickly()
        val event = state.edit { events.first { it.label == "dog" } }
        MomentDeepLinks.open(MomentDeepLink(event.id, event.camera, event.startTime))
        awaitGone(hasTestTag("${appName}_app"))
        CameraRobot(this).awaitOpen("Back Yard")
        awaitText("GO LIVE")
    }

    @Test
    fun assistantDismissalKeepsTheForegroundApp() = runRelayJourney {
        signIn.signInAs()
        openQuickly()
        ShellCommands.send(ShellCommand.Assistant)
        awaitTag("assistant_card")
        ShellCommands.send(ShellCommand.Assistant)
        awaitGone(hasTestTag("assistant_card"))
        awaitTag("${appName}_app")
        awaitGone(hasTestTag("quick_app_switcher"))
    }

    @Test
    fun drawerFromQuickSwitcherLaunchesWithoutLeavingOverlays() = runRelayJourney {
        signIn.signInAs()
        tapTag("bottom_nav_apps")
        tapTag("quick_switcher_drawer")
        awaitTag("shell_drawer")
        pressTag("drawer_$appName")
        awaitTag("${appName}_app")
        awaitGone(hasTestTag("shell_drawer"))
        awaitGone(hasTestTag("quick_app_switcher"))
    }
}
