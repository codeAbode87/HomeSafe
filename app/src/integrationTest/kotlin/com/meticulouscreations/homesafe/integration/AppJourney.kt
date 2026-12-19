package com.meticulouscreations.homesafe.integration

import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.MutableState
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.snapshots.Snapshot
import androidx.compose.ui.test.ComposeUiTest
import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.SemanticsNodeInteraction
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isRoot
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollToKey
import androidx.compose.ui.test.printToString
import com.meticulouscreations.homesafe.App
import com.meticulouscreations.homesafe.di.AppGraph
import com.meticulouscreations.homesafe.domain.model.LOCAL_SERVER_URL
import com.meticulouscreations.homesafe.domain.model.LocalServer
import com.meticulouscreations.homesafe.fakefrigate.FakeFrigateServer
import com.meticulouscreations.homesafe.fakefrigate.FakeFrigateState
import com.meticulouscreations.homesafe.fakefrigate.FakeRelayState
import com.meticulouscreations.homesafe.ui.LocalCompactLandscape
import com.meticulouscreations.homesafe.ui.LocalSidebar
import com.meticulouscreations.homesafe.ui.LocalTwoPanes
import com.meticulouscreations.homesafe.ui.components.LocalPictureInPicture
import com.meticulouscreations.homesafe.uitest.scrollIntoView
import kotlinx.coroutines.cancel
import kotlin.time.Duration
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.minutes
import kotlin.time.Duration.Companion.seconds
import kotlin.time.TimeSource

/**
 * Runs [block] against the whole app — [App] on a real [AppGraph], its real Ktor client,
 * repositories, Room database and view models — signed in to nothing yet, with a
 * [FakeFrigateServer] serving [state] on localhost for it to sign in to.
 *
 * This is the layer the screen-level tests in `src/uiTest` can't reach: whether the sign-in
 * screen, the shell, and every screen behind a `metroViewModel()` actually work together with
 * the data layer over HTTP. It runs on the JVM (desktop, in the unit-test job) and on an Android
 * emulator (the instrumented job), from the same source.
 *
 * The clock is frozen (`autoAdvance = false`) for the whole journey: the app has never-ending
 * frame loops (loading shimmers, live pills) that would keep an auto-advancing clock from ever
 * going idle. Every wait here therefore drives frames itself — see [awaitUntil].
 *
 * The journey takes the name of the test method that calls this — it is on the stack only here —
 * for its screenshots (see [AppJourney.snapshot]).
 */
@OptIn(ExperimentalTestApi::class)
internal fun runAppJourney(
    state: FakeFrigateState = FakeFrigateState.household(),
    window: JourneyWindow = JourneyWindow.PHONE,
    withRelay: Boolean = false,
    block: AppJourney.() -> Unit,
) = runJourney(callingJourneyName(), state, window, withRelay, block)

/**
 * The window a journey runs in: [width] × [height] in pixels where the platform can size one
 * (the desktop; null keeps the platform's own, a 1024 × 768 test window there and the emulator's
 * screen on Android), and whether the shell lays itself out with its [sidebar] (null lets the
 * window's width decide, as the app does), and in [twoPanes] (null, the same).
 */
internal class JourneyWindow(val width: Int? = null, val height: Int? = null, val sidebar: Boolean? = null, val twoPanes: Boolean? = null) {
    companion object {
        /**
         * A phone's layout, whatever window the journey has: the nav at the foot, the drawer, one
         * pane. What most journeys walk through, as the emulator's phone lays the app out.
         */
        val PHONE = JourneyWindow(sidebar = false, twoPanes = false)

        /** A laptop's window, as the desktop app opens at first. */
        val DESKTOP = JourneyWindow(width = 1280, height = 800)
    }
}

@OptIn(ExperimentalTestApi::class)
private fun runJourney(name: String, state: FakeFrigateState, window: JourneyWindow, withRelay: Boolean, block: AppJourney.() -> Unit) = runJourneyWindow(window.width, window.height, JOURNEY_TIMEOUT) {
    // Mid-month keeps the household's recent charges on the current bill even on the first of a month.
    val relay = FakeRelayState.household(RELAY_NOW) { RELAY_NOW }
    FakeFrigateServer(state, relay).start(relayPort = if (withRelay) 0 else null).use { server ->
        // No LAN route: on the household's Wi-Fi the real server answers the compiled-in LAN
        // address, and the app would show its cameras instead of the fake's.
        LocalServer.url = null
        val graph = journeyGraph(server)
        val watchdog = JourneyWatchdog(Thread.currentThread(), JOURNEY_WATCHDOG)
        val onScreen = mutableStateOf(true)
        // Null leaves the layout to the window the journey runs in, as the app itself does.
        val onItsSide = mutableStateOf<Boolean?>(null)
        val miniPlayer = mutableStateOf(false)
        var stuck = false
        try {
            mainClock.autoAdvance = false
            setContent {
                if (onScreen.value) {
                    CompositionLocalProvider(
                        LocalCompactLandscape provides onItsSide.value,
                        LocalPictureInPicture provides miniPlayer.value,
                        LocalSidebar provides window.sidebar,
                        LocalTwoPanes provides window.twoPanes,
                    ) { App(graph) }
                }
            }
            val journey = AppJourney(this, server, graph, name, onItsSide, miniPlayer)
            try {
                journey.block()
            } catch (failure: Throwable) {
                // Any failure but a stuck journey, whose UI thread may not answer a capture.
                if (failure !is InterruptedException) journey.snapshot("failed")
                throw failure
            }
            journey.snapshot("end")
        } catch (interrupted: InterruptedException) {
            stuck = true
            throw AssertionError(
                "The journey was stuck for $JOURNEY_WATCHDOG and was interrupted. Every thread at that moment:\n${watchdog.threadDump}" +
                    "\n--- Last requests to the fake server ---\n  " + server.requests.takeLast(20).joinToString("\n  "),
                interrupted,
            )
        } finally {
            LocalServer.url = LOCAL_SERVER_URL
            watchdog.cancel()
            // Each journey builds its own graph; don't leave this one's detection poller running beside the next.
            graph.detectionAlertService.stop()
            if (!stuck) clearTheStage(onScreen)
            // Nor what it listens to. On a device every journey runs in one process, each graph
            // registers a network callback, and Android refuses an app its hundredth.
            graph.appScope.cancel()
        }
    }
}

/**
 * Takes the app off screen and plays out the frames that follow, so no frame is left pending when
 * the test environment tears down. Teardown runs a pending frame on the test thread, and on
 * Android that frame's layout pass races the main thread drawing the same, still-visible
 * Activity: "performMeasureAndLayout called during measure layout" on the main thread, which
 * crashes the process and takes the rest of the suite with it. The app's frame loops (loading
 * shimmers, pulsing dots) mean there is nearly always a frame pending while it is on screen.
 */
@OptIn(ExperimentalTestApi::class)
private fun ComposeUiTest.clearTheStage(onScreen: MutableState<Boolean>) {
    runOnUiThread {
        onScreen.value = false
        Snapshot.sendApplyNotifications()
    }
    repeat(CLEAR_STAGE_FRAMES) { mainClock.advanceTimeByFrame() }
}

private const val RELAY_NOW = 1_797_681_600.0 // 2026-12-19 at noon UTC
private const val CLEAR_STAGE_FRAMES = 10

/** "HomeJourneyTest.showsEveryCamera": the journey test class and method on the call stack. */
private fun callingJourneyName(): String =
    Throwable().stackTrace
        .firstOrNull { it.className.substringAfterLast('.').endsWith("JourneyTest") }
        ?.let { "${it.className.substringAfterLast('.')}.${it.methodName}" }
        ?: "journey"

/**
 * Interrupts [testThread] if the journey is still running after [limit], having first taken
 * every thread's stack. A journey that blocks outright (a wait on the UI thread that never
 * returns, say) would otherwise sit there until CI kills the whole job, with nothing in the log
 * to say where; `runTest`'s own timeout can't fire while the test thread is blocked.
 */
private class JourneyWatchdog(testThread: Thread, limit: Duration) {
    @Volatile
    var threadDump: String = ""
        private set

    private val timer = Thread({
        try {
            Thread.sleep(limit.inWholeMilliseconds)
        } catch (_: InterruptedException) {
            return@Thread
        }
        threadDump = Thread.getAllStackTraces().entries.joinToString("\n") { (thread, frames) ->
            "\"${thread.name}\" ${thread.state}\n" + frames.take(40).joinToString("\n") { "    at $it" }
        }
        // Out through the process's stderr as well: if the UI thread is wedged, tearing the test
        // down can hang too and the failure never be reported. The raw descriptor gets past the
        // JVM test runner's capture; System.err is what Android sends to logcat, which CI prints
        // when the device suite hangs (scripts/run-instrumented-tests.sh).
        val report = "\n=== Stuck journey on ${testThread.name}; every thread:\n$threadDump\n===\n"
        runCatching {
            java.io.FileOutputStream(java.io.FileDescriptor.err).apply {
                write(report.toByteArray())
                flush()
            }
        }
        System.err.println(report)
        testThread.interrupt()
    }, "journey-watchdog").apply {
        isDaemon = true
        start()
    }

    fun cancel() = timer.interrupt()
}

/**
 * One journey through the app: the compose test driving it, the fake server behind it, and the
 * app graph under test. Screen-specific steps live in the robots ([signIn], [shell] and the
 * per-area ones built on [AppJourney]); what is here is the waiting, which all of them share.
 */
@OptIn(ExperimentalTestApi::class)
internal class AppJourney(
    val ui: ComposeUiTest,
    val server: FakeFrigateServer,
    val graph: AppGraph,
    /** Names this journey's screenshots; see [snapshot]. */
    val name: String = "journey",
    private val onItsSide: MutableState<Boolean?> = mutableStateOf(null),
    private val miniPlayer: MutableState<Boolean> = mutableStateOf(false),
) {
    private var snapshots = 0

    /**
     * Turns the phone: on its side ([onItsSide] true) the app lays itself out for a short, wide
     * window — the nav down the side, a camera full screen — and upright (false) for a tall one.
     * The window the journey runs in stays the size it is (a desktop window on the JVM, whatever
     * the emulator's is on Android), so this is the same app, signed in and wherever it had got
     * to, being told its window changed shape: what a rotation is to it, now that a rotation no
     * longer recreates the Activity.
     */
    fun turnPhone(onItsSide: Boolean) {
        ui.runOnUiThread {
            this.onItsSide.value = onItsSide
            Snapshot.sendApplyNotifications()
        }
        settle()
        snapshot(if (onItsSide) "turned on its side" else "turned upright")
    }

    /**
     * Shrinks the app to Android's floating mini player ([on] true), as leaving it from a camera's
     * screen does, and grows it back (false). As with [turnPhone] the window keeps its size: the app
     * is told, as the Activity tells it, that it is the mini player now (see `LocalPictureInPicture`).
     */
    fun floatInMiniPlayer(on: Boolean) {
        ui.runOnUiThread {
            miniPlayer.value = on
            Snapshot.sendApplyNotifications()
        }
        settle()
        snapshot(if (on) "in the mini player" else "out of the mini player")
    }

    val state: FakeFrigateState get() = server.state

    val signIn = SignInRobot(this)
    val shell = ShellRobot(this)

    /**
     * Drives frames until [condition] holds, or fails after [timeout] of real time with a dump
     * of what was on screen and what the server was asked — the only evidence a CI run leaves.
     * The clock is frozen, so each pass advances it one frame (recomposing whatever changed and
     * moving animations along) and then sleeps briefly so network responses can land.
     */
    fun awaitUntil(description: String, timeout: Duration = DEFAULT_WAIT, condition: () -> Boolean) {
        val deadline = TimeSource.Monotonic.markNow() + timeout
        var lastError: Throwable? = null
        while (true) {
            ui.mainClock.advanceTimeByFrame()
            val met = try {
                condition()
            } catch (error: AssertionError) {
                lastError = error
                false
            } catch (error: IllegalStateException) {
                // Only "nothing composed yet" is worth waiting out; anything else is a real failure
                // (say, an exception thrown during layout) and swallowing it would hide the cause.
                if (error.message?.contains("compose hierarch", ignoreCase = true) != true) throw error
                lastError = error
                false
            }
            if (met) return
            if (deadline.hasPassedNow()) {
                throw AssertionError("Timed out after $timeout waiting for $description.\n${diagnostics()}", lastError)
            }
            Thread.sleep(POLL_INTERVAL.inWholeMilliseconds)
        }
    }

    /** Advances the frozen clock by [duration] a frame at a time, e.g. to let a transition finish. */
    fun settle(duration: Duration = SETTLE) {
        val frames = (duration.inWholeMilliseconds / FRAME_MILLIS).coerceAtLeast(1)
        repeat(frames.toInt()) {
            ui.mainClock.advanceTimeByFrame()
            if (it % 4 == 0) Thread.sleep(1)
        }
    }

    /** How many nodes currently match [matcher] (merged tree). */
    fun count(matcher: SemanticsMatcher): Int = ui.onAllNodes(matcher).fetchSemanticsNodes().size

    fun exists(matcher: SemanticsMatcher): Boolean = count(matcher) > 0

    /** Waits for at least one node matching [matcher] and returns the first. */
    fun awaitNode(matcher: SemanticsMatcher, description: String = matcher.description, timeout: Duration = DEFAULT_WAIT): SemanticsNodeInteraction {
        awaitUntil("a node that is $description", timeout) { exists(matcher) }
        return ui.onAllNodes(matcher).onFirst()
    }

    /**
     * Waits until exactly one node matches [matcher] — no copy of it in a screen that is still
     * fading out — and returns it. What a tap should target.
     */
    fun awaitSingle(matcher: SemanticsMatcher, description: String = matcher.description, timeout: Duration = DEFAULT_WAIT): SemanticsNodeInteraction {
        awaitUntil("exactly one node that is $description", timeout) { count(matcher) == 1 }
        return ui.onNode(matcher)
    }

    fun awaitGone(matcher: SemanticsMatcher, description: String = matcher.description, timeout: Duration = DEFAULT_WAIT) {
        awaitUntil("no node to be $description", timeout) { !exists(matcher) }
    }

    fun awaitText(text: String, substring: Boolean = false, timeout: Duration = DEFAULT_WAIT): SemanticsNodeInteraction =
        awaitNode(hasText(text, substring = substring), "text \"$text\"", timeout)

    fun awaitTag(tag: String, timeout: Duration = DEFAULT_WAIT): SemanticsNodeInteraction = awaitNode(hasTestTag(tag), "tagged \"$tag\"", timeout)

    /**
     * Brings the item keyed [key] of the lazy list matching [list] on screen and waits for
     * [item] in it. Lazy lists only compose what fits, and on a phone-sized window (the JVM
     * test window is 1024x768) most of a list isn't there to be found until it is scrolled to.
     * A jump by key rather than a scroll by pixels: a lazy list animates `ScrollBy`, which a
     * frozen clock never finishes.
     */
    fun revealInList(list: SemanticsMatcher, key: Any, item: SemanticsMatcher, description: String = item.description) {
        awaitUntil("$description, scrolled to in the list") {
            exists(item) || run {
                // Throws while the list doesn't hold the key yet (still loading, say): try again next frame.
                runCatching { ui.onNode(list).performScrollToKey(key) }
                false
            }
        }
    }

    /**
     * Scrolls the node matching [matcher] into view, a step at a time (see the shared
     * [com.meticulouscreations.homesafe.uitest.scrollIntoView]; not `performScrollTo()`, which
     * never returns under the frozen clock).
     */
    fun scrollIntoView(matcher: SemanticsMatcher, description: String = matcher.description) {
        awaitNode(matcher, description)
        try {
            ui.scrollIntoView(ui.onAllNodes(matcher).onFirst()) { settle(SCROLL_SETTLE) }
        } catch (error: AssertionError) {
            throw AssertionError("Couldn't scroll $description into view.\n${diagnostics()}", error)
        }
    }

    /** Taps the one node matching [matcher] once the screen has settled on it, then lets the tap's effects start. */
    fun tap(matcher: SemanticsMatcher, description: String = matcher.description) {
        awaitSingle(matcher, description).performClick()
        settle(TAP_SETTLE)
        snapshot("after tap on $description")
    }

    /**
     * Saves what is on screen as `<journey>/<nn>-<step>.png` where the platform can (the device
     * runs can't yet, see saveJourneyScreen) and does nothing otherwise. Every tap takes one (the robots' presses through a click action too), and so do
     * the end of a journey and a failure, so a run leaves a flipbook of the journey an agent or a
     * reviewer can page through. Best effort: a capture that fails never fails the journey.
     */
    fun snapshot(step: String) {
        val file = (++snapshots).toString().padStart(2, '0') + "-" +
            step.lowercase().replace(Regex("[^a-z0-9]+"), "-").trim('-').take(MAX_STEP_NAME)
        runCatching { saveJourneyScreen(ui, name, file) }
            .onFailure { println("Couldn't save the $name screenshot \"$file\": $it") }
    }

    fun tapText(text: String, substring: Boolean = false) = tap(hasText(text, substring = substring), "text \"$text\"")

    /** The screen as the semantics tree sees it, plus the server's side of the story. */
    fun diagnostics(): String {
        val tree = runCatching { ui.onAllNodes(isRoot()).printToString(maxDepth = Int.MAX_VALUE) }.getOrElse { "<no semantics tree: $it>" }
        val requests = server.requests.takeLast(DIAGNOSTIC_REQUESTS).joinToString("\n  ", prefix = "  ")
        val unhandled = server.unhandled.joinToString("\n  ", prefix = "  ")
        return "--- Semantics tree ---\n$tree\n--- Last requests to the fake server ---\n$requests\n--- Unhandled by the fake server ---\n$unhandled"
    }

    companion object {
        /** Real time allowed for one step: a sign-in, a screen's first load. Generous for a cold emulator. */
        val DEFAULT_WAIT: Duration = 20.seconds

        private val POLL_INTERVAL: Duration = 10.milliseconds
        private val SETTLE: Duration = 1.seconds
        private val TAP_SETTLE: Duration = 500.milliseconds
        private const val FRAME_MILLIS = 16L
        private const val DIAGNOSTIC_REQUESTS = 30
        private val SCROLL_SETTLE: Duration = 600.milliseconds
        private const val MAX_STEP_NAME = 60
    }
}

/** A whole journey, sign-in included; well past the sum of its steps so a slow emulator fails on a step, not on this. */
private val JOURNEY_TIMEOUT: Duration = 5.minutes

/** How long a journey may run before it is presumed stuck and interrupted with a thread dump. */
private val JOURNEY_WATCHDOG: Duration = 4.minutes
