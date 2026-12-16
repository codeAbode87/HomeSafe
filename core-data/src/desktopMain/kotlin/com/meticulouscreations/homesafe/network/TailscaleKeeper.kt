package com.meticulouscreations.homesafe.network

import com.meticulouscreations.homesafe.ProcessOutcome
import com.meticulouscreations.homesafe.isMacOs
import com.meticulouscreations.homesafe.runProcess
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.runInterruptible
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.io.File
import kotlin.time.TimeSource

/** What `tailscale status --json` says of the VPN on this computer. */
internal enum class TailscaleBackend {
    /** Connected to the tailnet. */
    Running,

    /** Signed in, with the VPN switched off: `tailscale up` turns it back on. */
    Stopped,

    /** Signed out, or waiting on an admin's approval: only the person can fix that, in Tailscale. */
    NeedsLogin,

    /** Busy coming up. */
    Starting,

    /** Nothing answered: Tailscale.app isn't running, so its VPN isn't either. */
    Unreachable,

    /** An answer this doesn't know. */
    Unknown,
}

/** Reads [outcome], from `tailscale status --json` (null if it couldn't run or didn't finish). */
internal fun tailscaleBackend(outcome: ProcessOutcome?): TailscaleBackend {
    if (outcome == null) return TailscaleBackend.Unreachable
    // The JSON comes on stdout even when stopped; stderr carries warnings such as a client/daemon version mismatch.
    val state = BACKEND_STATE.find(outcome.output.decodeToString())?.groupValues?.get(1)
    return when (state) {
        "Running" -> TailscaleBackend.Running
        "Stopped" -> TailscaleBackend.Stopped
        "NeedsLogin", "NeedsMachineAuth" -> TailscaleBackend.NeedsLogin
        "NoState", "Starting" -> TailscaleBackend.Starting
        null -> if (outcome.exitCode != 0) TailscaleBackend.Unreachable else TailscaleBackend.Unknown
        else -> TailscaleBackend.Unknown
    }
}

private val BACKEND_STATE = Regex(""""BackendState"\s*:\s*"(\w+)"""")

/** What [TailscaleKeeper.ensureConnected] found, and what it did about it. */
internal enum class TailscaleCheck { AlreadyConnected, Reconnected, NeedsLogin, Failed, NotInstalled }

/**
 * Keeps this Mac on the tailnet while HomeSafe runs, since everything the app shows comes from the
 * home server through it: at launch, every [INTERVAL_MS] after that, and shortly after the Mac
 * wakes. Each time it asks Tailscale's CLI how things stand; if Tailscale.app isn't running it
 * opens it in the background, and if the VPN is off it switches it on with a bare `tailscale up`.
 * A sign-in it can't do; the app's connection notice sends the person to Tailscale for that.
 *
 * `tailscale up` is given no flags at all: on a computer whose settings aren't Tailscale's
 * defaults, any flag (even `--timeout`) makes it refuse and ask for every setting to be restated,
 * where a bare `up` only turns the VPN on and keeps the rest.
 */
internal class TailscaleKeeper(
    private val cli: () -> String?,
    private val run: suspend (List<String>, Long) -> ProcessOutcome?,
    private val pause: suspend (Long) -> Unit = { delay(it) },
) {
    private val checking = Mutex()

    suspend fun ensureConnected(): TailscaleCheck = checking.withLock {
        val tailscale = cli() ?: return TailscaleCheck.NotInstalled
        val first = status(tailscale)
        var state = if (first == TailscaleBackend.Starting) settle(tailscale) else first

        if (state == TailscaleBackend.Unreachable) {
            // The VPN lives in Tailscale.app on a Mac. `-g` opens it behind HomeSafe, as a login item would.
            run(listOf("open", "-g", "-a", "Tailscale"), OPEN_TIMEOUT_SECONDS)
            state = settle(tailscale)
        }
        when (state) {
            TailscaleBackend.Running -> return if (first == TailscaleBackend.Running) TailscaleCheck.AlreadyConnected else TailscaleCheck.Reconnected
            TailscaleBackend.NeedsLogin -> return TailscaleCheck.NeedsLogin
            TailscaleBackend.Unreachable -> return TailscaleCheck.Failed
            else -> Unit
        }

        run(listOf(tailscale, "up"), UP_TIMEOUT_SECONDS)
        repeat(UP_POLLS) {
            when (status(tailscale)) {
                TailscaleBackend.Running -> return TailscaleCheck.Reconnected
                TailscaleBackend.NeedsLogin -> return TailscaleCheck.NeedsLogin
                else -> pause(POLL_MS)
            }
        }
        TailscaleCheck.Failed
    }

    private suspend fun status(tailscale: String): TailscaleBackend =
        tailscaleBackend(run(listOf(tailscale, "status", "--json"), STATUS_TIMEOUT_SECONDS))

    /** Waits for Tailscale to finish coming up (or to answer at all), for at most [SETTLE_POLLS] looks. */
    private suspend fun settle(tailscale: String): TailscaleBackend {
        var state = TailscaleBackend.Starting
        repeat(SETTLE_POLLS) {
            pause(POLL_MS)
            state = status(tailscale)
            if (state != TailscaleBackend.Starting && state != TailscaleBackend.Unreachable) return state
        }
        return state
    }

    companion object {
        const val INTERVAL_MS = 15 * 60_000L
        private const val STATUS_TIMEOUT_SECONDS = 15L
        private const val OPEN_TIMEOUT_SECONDS = 15L
        private const val UP_TIMEOUT_SECONDS = 45L
        private const val POLL_MS = 2_500L
        private const val SETTLE_POLLS = 12
        private const val UP_POLLS = 6
    }
}

/**
 * The [TailscaleKeeper] the desktop app runs ([start] at launch). Only on a Mac with Tailscale
 * installed; anywhere else it does nothing. `-Dhomesafe.keepTailscale=false` turns it off.
 */
object DesktopTailscale {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var job: Job? = null

    private val keeper = TailscaleKeeper(
        cli = ::tailscaleCli,
        run = { command, timeoutSeconds -> runInterruptible { runProcess(command, timeoutSeconds = timeoutSeconds) } },
    )

    fun start() {
        if (!isMacOs || job != null || System.getProperty("homesafe.keepTailscale") == "false") return
        job = scope.launch {
            runCatching { keeper.ensureConnected() }
            // The 15 minutes on the monotonic clock, which a change to the Mac's time can't move.
            var lastCheck = TimeSource.Monotonic.markNow()
            while (isActive) {
                // Looked at every half minute so a wake is noticed: the monotonic clock, which
                // `delay` runs on, stops while the Mac sleeps, but the wall clock keeps going.
                val before = System.currentTimeMillis()
                delay(TICK_MS)
                val woke = System.currentTimeMillis() - before > TICK_MS + WAKE_GAP_MS
                if (woke) delay(AFTER_WAKE_MS) // Wi-Fi and Tailscale need a moment once the lid opens.
                if (woke || lastCheck.elapsedNow().inWholeMilliseconds >= TailscaleKeeper.INTERVAL_MS) {
                    runCatching { keeper.ensureConnected() }
                    lastCheck = TimeSource.Monotonic.markNow()
                }
            }
        }
    }

    private const val TICK_MS = 30_000L
    private const val WAKE_GAP_MS = 60_000L
    private const val AFTER_WAKE_MS = 20_000L
}

/** Tailscale's CLI: the Mac app's own binary is one, and Homebrew's or the open-source build's is the other. */
private fun tailscaleCli(): String? = listOf(
    "/Applications/Tailscale.app/Contents/MacOS/Tailscale",
    "${System.getProperty("user.home")}/Applications/Tailscale.app/Contents/MacOS/Tailscale",
    "/usr/local/bin/tailscale",
    "/opt/homebrew/bin/tailscale",
).firstOrNull { File(it).canExecute() }
