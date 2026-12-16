package com.meticulouscreations.homesafe.network

import com.meticulouscreations.homesafe.ProcessOutcome
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse

/** `tailscale status --json` as the CLI prints it: the state on stdout, warnings on stderr, nothing at all when no daemon answers. */
class TailscaleStatusTest {
    @Test
    fun statusIsReadFromStdoutDespiteWarnings() {
        fun backend(stdout: String, exit: Int = 0) = tailscaleBackend(ProcessOutcome(exit, stdout.encodeToByteArray(), WARNING))
        assertEquals(TailscaleBackend.Running, backend("""{"BackendState": "Running"}"""))
        assertEquals(TailscaleBackend.Stopped, backend("""{"BackendState":"Stopped"}""", exit = 0))
        assertEquals(TailscaleBackend.NeedsLogin, backend("""{"BackendState":"NeedsMachineAuth"}"""))
        assertEquals(TailscaleBackend.Starting, backend("""{"BackendState":"NoState"}"""))
        assertEquals(TailscaleBackend.Unreachable, backend("", exit = 1))
        assertEquals(TailscaleBackend.Unreachable, tailscaleBackend(null))
        assertFalse(backend("{}") == TailscaleBackend.Running)
    }

    private companion object {
        val WARNING = """Warning: client version "1.106.4" != tailscaled server version "1.106.3"""".encodeToByteArray()
    }
}
