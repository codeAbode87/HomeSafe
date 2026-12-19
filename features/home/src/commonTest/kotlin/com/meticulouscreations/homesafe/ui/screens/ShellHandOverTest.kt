package com.meticulouscreations.homesafe.ui.screens

import com.meticulouscreations.homesafe.navigation.PackageDeepLink
import com.meticulouscreations.homesafe.navigation.PackageDeepLinks
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** A notification's tap while the sign-in screen dissolves into the shell, both of them composed and listening. */
@OptIn(ExperimentalCoroutinesApi::class)
class ShellHandOverTest {

    @Test
    fun aTapDuringTheHandOverIsTheShells() = runTest {
        val signIn = ShellNavigation()
        val shell = ShellNavigation()
        // The sign-in screen has listened for longer, so it would hear the tap first.
        val before = launch { signIn.openPackagesFromNotifications() }
        runCurrent()
        signIn.handOver()
        val after = launch { shell.openPackagesFromNotifications() }
        runCurrent()

        val link = PackageDeepLink("p1")
        PackageDeepLinks.open(link)
        runCurrent()
        assertFalse(signIn.appOpen)
        assertTrue(shell.isOpen(InnerApp.PACKAGES))
        assertEquals(link, shell.packageLink)
        assertNull(PackageDeepLinks.pending.value)
        assertTrue(before.isCompleted)
        after.cancel()
    }

    @Test
    fun aTapJustBeforeTheHandOverWaitsForTheShell() = runTest {
        val signIn = ShellNavigation()
        val before = launch { signIn.openPackagesFromNotifications() }
        runCurrent()
        // Tapped, and handed over before the sign-in screen got to run.
        PackageDeepLinks.open(PackageDeepLink("p1"))
        signIn.handOver()
        runCurrent()
        assertFalse(signIn.appOpen)

        val shell = ShellNavigation()
        val after = launch { shell.openPackagesFromNotifications() }
        runCurrent()
        assertTrue(shell.isOpen(InnerApp.PACKAGES))
        before.cancel()
        after.cancel()
    }
}
