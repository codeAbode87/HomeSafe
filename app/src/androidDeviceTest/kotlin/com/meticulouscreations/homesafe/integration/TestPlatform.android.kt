package com.meticulouscreations.homesafe.integration

import android.Manifest
import android.content.Context
import android.content.ContextWrapper
import android.content.pm.PackageManager
import androidx.compose.ui.test.ComposeUiTest
import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.v2.runComposeUiTest
import androidx.test.platform.app.InstrumentationRegistry
import com.meticulouscreations.homesafe.PlatformContext

/**
 * The test APK's context with location refused. The emulator suites install their APKs with every
 * permission granted and apksim doesn't, so without this Weather opens on "My location" on one and
 * on its welcome page on the other.
 */
private class NoLocationContext(base: Context) : ContextWrapper(base) {
    override fun getApplicationContext(): Context = this

    override fun checkPermission(permission: String, pid: Int, uid: Int): Int =
        if (permission in LOCATION_PERMISSIONS) PackageManager.PERMISSION_DENIED else super.checkPermission(permission, pid, uid)

    private companion object {
        val LOCATION_PERMISSIONS = setOf(
            Manifest.permission.ACCESS_FINE_LOCATION,
            Manifest.permission.ACCESS_COARSE_LOCATION,
            Manifest.permission.ACCESS_BACKGROUND_LOCATION,
        )
    }
}

/**
 * What the app graph is built with in the on-device integration journeys: the test APK's own
 * context. Not an Activity, so biometrics resolve to the headless store and location to its
 * no-activity path, as they would for a graph built by a background wake.
 */
internal fun testPlatformContext(): PlatformContext =
    PlatformContext(NoLocationContext(InstrumentationRegistry.getInstrumentation().targetContext.applicationContext))

/**
 * Where a journey would save what is on screen. On a device the files would need pulling off it,
 * so a snapshot is a no-op; a failing journey still prints the screen's semantics tree.
 */
@OptIn(ExperimentalTestApi::class)
@Suppress("UNUSED_PARAMETER")
internal fun saveJourneyScreen(ui: ComposeUiTest, journey: String, step: String) = Unit

/** A journey on the emulator's screen, whatever size was asked for: a device's window is the device's. */
@OptIn(ExperimentalTestApi::class)
@Suppress("UNUSED_PARAMETER")
internal fun runJourneyWindow(width: Int?, height: Int?, timeout: kotlin.time.Duration, block: suspend ComposeUiTest.() -> Unit) =
    runComposeUiTest(testTimeout = timeout, block = block)
