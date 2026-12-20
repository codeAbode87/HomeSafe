package com.meticulouscreations.homesafe.integration

import androidx.compose.ui.test.hasTestTag
import com.meticulouscreations.homesafe.navigation.TopLevelRoute
import com.meticulouscreations.homesafe.ui.screens.SIDEBAR_TEST_TAG
import kotlin.test.Test

class DesktopBreakpointJourneyTest {
    private fun checkWindow(width: Int, height: Int, sidebar: Boolean) =
        runAppJourney(window = JourneyWindow(width, height)) {
            signIn.awaitForm()
            settle()
            snapshot("sign in $width")
            signIn.signInAs()
            shell.awaitSelected(TopLevelRoute.Home)
            if (sidebar) {
                awaitTag(SIDEBAR_TEST_TAG)
                awaitGone(hasTestTag("bottom_nav_apps"))
            } else {
                awaitTag("bottom_nav_apps")
                awaitGone(hasTestTag(SIDEBAR_TEST_TAG))
            }
            shell.openTab(TopLevelRoute.Settings)
            awaitTag("settings_maps")
            settle()
            snapshot("settings $width")
            shell.openTab(TopLevelRoute.Home)
            shell.awaitCameraCard("back_yard", "Back Yard")
        }

    @Test
    fun phonePortrait() = checkWindow(360, 740, sidebar = false)

    @Test
    fun phoneLandscape() = checkWindow(740, 360, sidebar = false)

    @Test
    fun lastWidthWithDrawer() = checkWindow(839, 900, sidebar = false)

    @Test
    fun firstWidthWithSidebar() = checkWindow(840, 900, sidebar = true)

    @Test
    fun tabletPortrait() = checkWindow(900, 1200, sidebar = true)

    @Test
    fun wideDesktop() = checkWindow(1440, 900, sidebar = true)
}
