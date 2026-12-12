package com.meticulouscreations.homesafe.network

import com.meticulouscreations.homesafe.ProcessOutcome
import kotlinx.coroutines.test.runTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * The desktop app keeps the Mac on the tailnet by asking Tailscale's CLI how it stands and, when it
 * isn't up, opening Tailscale.app and running a bare `tailscale up`. A fake Tailscale here answers
 * each command as the real one would in that state.
 */
class TailscaleKeeperTest {
    private class FakeTailscale(var state: String?) {
        val commands = mutableListOf<List<String>>()

        /** What `up` leaves behind; `open` brings the daemon up in [afterOpen]. */
        var afterUp: String? = "Running"
        var afterOpen: String? = "Stopped"

        fun run(command: List<String>): ProcessOutcome? {
            commands += command
            return when {
                command.first() == "open" -> {
                    state = afterOpen
                    ProcessOutcome(0, ByteArray(0), ByteArray(0))
                }

                command.drop(1) == listOf("up") -> {
                    if (state != null) state = afterUp
                    ProcessOutcome(0, ByteArray(0), ByteArray(0))
                }

                command.drop(1) == listOf("status", "--json") -> state?.let {
                    ProcessOutcome(0, """{"Version":"1.106.3","BackendState":"$it","TailscaleIPs":["100.101.102.103"]}""".encodeToByteArray(), WARNING)
                } ?: ProcessOutcome(1, ByteArray(0), "failed to connect to local Tailscale service".encodeToByteArray())

                else -> error("unexpected command $command")
            }
        }

        fun keeper() = TailscaleKeeper(cli = { CLI }, run = { command, _ -> run(command) }, pause = {})

        val ups get() = commands.filter { it.drop(1) == listOf("up") }
        val opens get() = commands.filter { it.first() == "open" }
    }

    @Test
    fun connectedIsLeftAlone() = runTest {
        val tailscale = FakeTailscale("Running")
        assertEquals(TailscaleCheck.AlreadyConnected, tailscale.keeper().ensureConnected())
        assertTrue(tailscale.ups.isEmpty())
        assertTrue(tailscale.opens.isEmpty())
    }

    @Test
    fun switchedOffIsSwitchedOnWithABareUp() = runTest {
        val tailscale = FakeTailscale("Stopped")
        assertEquals(TailscaleCheck.Reconnected, tailscale.keeper().ensureConnected())
        // No flags: any one makes Tailscale ask for every non-default setting to be restated.
        assertEquals(listOf(listOf(CLI, "up")), tailscale.ups)
    }

    @Test
    fun aClosedTailscaleAppIsOpenedInTheBackgroundThenConnected() = runTest {
        val tailscale = FakeTailscale(null)
        assertEquals(TailscaleCheck.Reconnected, tailscale.keeper().ensureConnected())
        assertEquals(listOf(listOf("open", "-g", "-a", "Tailscale")), tailscale.opens)
        assertEquals(1, tailscale.ups.size)
    }

    @Test
    fun anAppThatComesUpConnectedNeedsNoUp() = runTest {
        val tailscale = FakeTailscale(null).apply { afterOpen = "Running" }
        assertEquals(TailscaleCheck.Reconnected, tailscale.keeper().ensureConnected())
        assertTrue(tailscale.ups.isEmpty())
    }

    @Test
    fun aTailscaleStillStartingIsWaitedForNotRestarted() = runTest {
        // As right after Tailscale.app opens: NoState for a moment, then connected by itself.
        val tailscale = FakeTailscale("NoState")
        val keeper = TailscaleKeeper(cli = { CLI }, run = { command, _ -> tailscale.run(command) }, pause = { tailscale.state = "Running" })
        assertEquals(TailscaleCheck.Reconnected, keeper.ensureConnected())
        assertTrue(tailscale.ups.isEmpty())
    }

    @Test
    fun aTailscaleThatStartsSwitchedOffIsSwitchedOn() = runTest {
        val tailscale = FakeTailscale("Starting")
        val keeper = TailscaleKeeper(cli = { CLI }, run = { command, _ -> tailscale.run(command) }, pause = { if (tailscale.state == "Starting") tailscale.state = "Stopped" })
        assertEquals(TailscaleCheck.Reconnected, keeper.ensureConnected())
        assertEquals(1, tailscale.ups.size)
    }

    @Test
    fun aSignInFoundOnceTheAppOpensIsLeftToThePerson() = runTest {
        val tailscale = FakeTailscale(null).apply { afterOpen = "NeedsLogin" }
        assertEquals(TailscaleCheck.NeedsLogin, tailscale.keeper().ensureConnected())
        assertTrue(tailscale.ups.isEmpty())
    }

    @Test
    fun aSignInIsLeftToThePerson() = runTest {
        val tailscale = FakeTailscale("NeedsLogin")
        assertEquals(TailscaleCheck.NeedsLogin, tailscale.keeper().ensureConnected())
        assertTrue(tailscale.ups.isEmpty())
    }

    @Test
    fun anAppThatNeverAnswersIsAFailureWithoutAnUp() = runTest {
        val tailscale = FakeTailscale(null).apply { afterOpen = null }
        assertEquals(TailscaleCheck.Failed, tailscale.keeper().ensureConnected())
        assertTrue(tailscale.ups.isEmpty())
    }

    @Test
    fun anUpThatDoesntTakeIsAFailure() = runTest {
        val tailscale = FakeTailscale("Stopped").apply { afterUp = "Stopped" }
        assertEquals(TailscaleCheck.Failed, tailscale.keeper().ensureConnected())
    }

    @Test
    fun withoutTailscaleThereIsNothingToDo() = runTest {
        val keeper = TailscaleKeeper(cli = { null }, run = { _, _ -> error("nothing should run") }, pause = {})
        assertEquals(TailscaleCheck.NotInstalled, keeper.ensureConnected())
    }

    private companion object {
        const val CLI = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
        val WARNING = """Warning: client version "1.106.4" != tailscaled server version "1.106.3"""".encodeToByteArray()
    }
}
