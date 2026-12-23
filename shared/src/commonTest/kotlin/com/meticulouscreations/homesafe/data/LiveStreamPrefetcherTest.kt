package com.meticulouscreations.homesafe.data

import com.meticulouscreations.homesafe.domain.model.ActiveConnection
import com.meticulouscreations.homesafe.domain.model.Camera
import com.meticulouscreations.homesafe.domain.model.ConnectionRecord
import com.meticulouscreations.homesafe.domain.model.ConnectionRoute
import com.meticulouscreations.homesafe.domain.model.SavedCredentials
import com.meticulouscreations.homesafe.domain.repository.ConnectionRepository
import com.meticulouscreations.homesafe.domain.repository.NestCameraRepository
import com.meticulouscreations.homesafe.ui.components.LivePlayerPrefetch
import com.meticulouscreations.homesafe.ui.components.LivePrefetch
import com.meticulouscreations.homesafe.ui.components.VideoSource
import com.meticulouscreations.homesafe.ui.components.WebRtcEndpoint
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.biometric_name_generic
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.withContext
import kotlinx.coroutines.yield
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue
import kotlin.test.fail

class LiveStreamPrefetcherTest {

    private val serverUrl = "http://100.64.0.1:8971"
    private val localUrl = "http://192.168.68.55:8971"
    private val mediaUrls = FrigateMediaUrlRepository()

    private class FakeConnection : ConnectionRepository {
        override val activeConnection = MutableStateFlow<ActiveConnection?>(null)
        override val expectedConnection = MutableStateFlow<ActiveConnection?>(null)
        override val currentServerUrl = MutableStateFlow<String?>(null)
        override val mostRecentConnection = MutableStateFlow<ConnectionRecord?>(null)
        override val biometricLoginAvailable = false
        override val biometricDisplayName = Res.string.biometric_name_generic
        override fun hasSavedBiometricCredentials() = false
        override suspend fun connect(serverUrl: String, localUrl: String?, username: String, password: String) = fail("unused")
        override suspend fun signInWithBiometrics(onCredentialsUnlocked: () -> Unit) = fail("unused")
        override suspend fun saveBiometricCredentials(credentials: SavedCredentials) = fail("unused")
        override fun forgetBiometricCredentials() = Unit
        override fun onAppVisibilityChanged(visible: Boolean) = Unit
    }

    private class RecordingPrefetch : LivePlayerPrefetch {
        val prefetched = mutableListOf<List<LivePrefetch>>()
        val prepared = mutableListOf<Int>()
        var cancels = 0
        override fun prepare(count: Int) {
            prepared += count
        }
        override fun prefetch(streams: List<LivePrefetch>) {
            prefetched += streams
        }
        override fun cancel() {
            cancels++
        }
    }

    /** Records which servers the launch asked for their Nest cameras. */
    private class RecordingNestCameras : NestCameraRepository {
        val askedFor = mutableListOf<ActiveConnection>()
        override fun observeNestCameras(): Flow<List<Camera>?> = fail("unused")
        override suspend fun refresh() = fail("unused")
        override suspend fun refresh(connection: ActiveConnection) {
            askedFor += connection
        }

        /** The servers told their Nest cameras are wanted, null for "the connected one"; [answer] is when each says it's ready. */
        val woken = mutableListOf<ActiveConnection?>()
        var answer = CompletableDeferred(Unit)
        override suspend fun wake() {
            woken += null
        }
        override suspend fun wake(connection: ActiveConnection) {
            woken += connection
            answer.await()
        }
    }

    private inner class Harness(scope: TestScope) {
        val connection = FakeConnection()
        val cameraDao = InMemoryCameraDao()
        val cameraListDao = InMemoryCameraListDao()
        val nestCameras = RecordingNestCameras()
        val players = RecordingPrefetch()
        val inForeground = MutableStateFlow(true)
        val prefetcher = LiveStreamPrefetcher(connection, cameraDao, cameraListDao, nestCameras, mediaUrls, players, scope.backgroundScope).also {
            it.inForeground = inForeground
            it.start()
        }

        suspend fun cache(server: String, vararg cameras: CameraEntity) =
            cameraDao.insertAll(cameras.map { it.copy(serverUrl = server) })
    }

    /** backgroundScope isn't driven by advanceUntilIdle() in this coroutines-test version; yield and hop instead. */
    private suspend fun settle() {
        repeat(5) {
            repeat(20) { yield() }
            withContext(Dispatchers.Default) { delay(10) }
        }
    }

    private fun camera(name: String, enabled: Boolean = true) =
        CameraEntity(serverUrl = "", name = name, enabled = enabled, liveStreamName = name, gridStreamName = "${name}_sub")

    /** What a Home card builds for [name] on [activeUrl] — the grid stream, silent WebRTC — under the key it binds with. */
    private fun gridCard(activeUrl: String, name: String) = LivePrefetch(
        playerKey = name,
        source = VideoSource.Live(
            url = mediaUrls.liveStreamUrl(activeUrl, "${name}_sub"),
            webRtc = WebRtcEndpoint(mediaUrls.liveWebRtcSignalingUrl(activeUrl, "${name}_sub"), audio = false),
        ),
    )

    @Test
    fun startsTheGridStreamsOnTheExpectedAddress_forEnabledCamerasOnly() = runTest {
        val h = Harness(this)
        h.cache(serverUrl, camera("driveway"), camera("porch"), camera("attic", enabled = false))

        h.connection.expectedConnection.value = ActiveConnection(serverUrl, localUrl, ConnectionRoute.LOCAL_NETWORK)
        settle()

        assertEquals(listOf(listOf(gridCard(localUrl, "driveway"), gridCard(localUrl, "porch"))), h.players.prefetched)
    }

    @Test
    fun startsTheNestCamerasKeptFromLastTimeAfterFrigatesAndAsksForTheListAgain() = runTest {
        val h = Harness(this)
        h.cache(serverUrl, camera("driveway"))
        h.cameraListDao.insertNestCameras(
            listOf(NestCameraEntity(serverUrl, "living_room", gridStreamName = "living_room_sub"), NestCameraEntity(serverUrl, "outdoor_doorbell")),
        )
        val expected = ActiveConnection(serverUrl, localUrl, ConnectionRoute.LOCAL_NETWORK)

        h.connection.expectedConnection.value = expected
        settle()

        // A Nest card plays its grid stream (or its own) under the camera's name, silent, as HomeViewModel.tile builds it.
        fun nestCard(name: String, stream: String = name) = LivePrefetch(
            playerKey = name,
            source = VideoSource.Live(
                url = mediaUrls.liveStreamUrl(localUrl, stream),
                webRtc = WebRtcEndpoint(mediaUrls.liveWebRtcSignalingUrl(localUrl, stream), audio = false),
            ),
        )
        val driveway = gridCard(localUrl, "driveway")
        assertEquals(
            listOf(listOf(driveway), listOf(driveway, nestCard("living_room", "living_room_sub"), nestCard("outdoor_doorbell"))),
            h.players.prefetched,
        )
        assertEquals(listOf<ActiveConnection?>(expected), h.nestCameras.woken)
        assertEquals(listOf(expected), h.nestCameras.askedFor, "so a Nest camera added since last time is there too")
    }

    @Test
    fun aNestCameraFrigateReadsIsStartedOnceAndCountsWithTheNestOnes() = runTest {
        val h = Harness(this)
        h.cache(serverUrl, camera("driveway"), camera("living_room"))
        h.cameraListDao.insertNestCameras(
            listOf(NestCameraEntity(serverUrl, "living_room", gridStreamName = "living_room_sub"), NestCameraEntity(serverUrl, "kitchen")),
        )
        h.connection.expectedConnection.value = ActiveConnection(serverUrl, localUrl, ConnectionRoute.LOCAL_NETWORK)
        settle()

        val kitchen = LivePrefetch(
            playerKey = "kitchen",
            source = VideoSource.Live(
                url = mediaUrls.liveStreamUrl(localUrl, "kitchen"),
                webRtc = WebRtcEndpoint(mediaUrls.liveWebRtcSignalingUrl(localUrl, "kitchen"), audio = false),
            ),
        )
        val driveway = gridCard(localUrl, "driveway")
        assertEquals(listOf(listOf(driveway), listOf(driveway, gridCard(localUrl, "living_room"), kitchen)), h.players.prefetched)
    }

    /** A launch with one Frigate camera and one Nest camera whose server hasn't yet said it is awake. */
    private suspend fun TestScope.launchedWhileNestWakes(expected: ActiveConnection): Harness {
        val h = Harness(this)
        h.cache(serverUrl, camera("driveway"))
        h.cameraListDao.insertNestCameras(listOf(NestCameraEntity(serverUrl, "kitchen")))
        h.nestCameras.answer = CompletableDeferred()
        h.connection.expectedConnection.value = expected
        settle()
        assertEquals(listOf(listOf("driveway")), h.players.prefetched.map { started -> started.map { it.playerKey } }, "Frigate's don't wait")
        return h
    }

    @Test
    fun theNestCamerasWaitForTheServerToWakeThem_evenPastTheSignInLanding() = runTest {
        val expected = ActiveConnection(serverUrl, localUrl, ConnectionRoute.LOCAL_NETWORK)
        val h = launchedWhileNestWakes(expected)
        h.connection.activeConnection.value = expected
        h.connection.expectedConnection.value = null
        settle()

        h.nestCameras.answer.complete(Unit)
        settle()
        assertEquals(listOf("driveway", "kitchen"), h.players.prefetched.last().map { it.playerKey })
        assertEquals(0, h.players.cancels)
    }

    @Test
    fun theNestCamerasAreNotStartedAfterASignInThatFailedWhileTheyWoke() = runTest {
        val h = launchedWhileNestWakes(ActiveConnection(serverUrl, localUrl, ConnectionRoute.LOCAL_NETWORK))
        h.connection.expectedConnection.value = null
        settle()
        h.nestCameras.answer.complete(Unit)
        settle()

        assertEquals(1, h.players.prefetched.size)
        assertEquals(1, h.players.cancels)
    }

    @Test
    fun comingBackOnScreenWakesTheNestCamerasAgain() = runTest {
        val h = Harness(this)
        settle()
        assertTrue(h.nestCameras.woken.isEmpty(), "the launch is the prefetch's to cover")

        h.inForeground.value = false
        settle()
        assertTrue(h.nestCameras.woken.isEmpty())
        h.inForeground.value = true
        settle()
        assertEquals(listOf<ActiveConnection?>(null), h.nestCameras.woken)
    }

    @Test
    fun findsCamerasFiledUnderTheOtherScheme() = runTest {
        val h = Harness(this)
        // The saved login says https; the server answered on http, and filed its cameras there.
        h.cache(serverUrl, camera("driveway"))

        h.connection.expectedConnection.value = ActiveConnection("https://100.64.0.1:8971", localUrl, ConnectionRoute.LOCAL_NETWORK)
        settle()

        assertEquals(listOf(listOf(gridCard(localUrl, "driveway"))), h.players.prefetched)
    }

    @Test
    fun preparesAnOfferPerCachedCameraOfTheLastServer_atLaunch() = runTest {
        val connection = FakeConnection()
        val cameraDao = InMemoryCameraDao()
        val players = RecordingPrefetch()
        cameraDao.insertAll(listOf(camera("driveway"), camera("porch"), camera("attic", enabled = false)).map { it.copy(serverUrl = serverUrl) })
        connection.mostRecentConnection.value = ConnectionRecord(serverUrl, localUrl, connectedAtEpochMillis = 0)

        LiveStreamPrefetcher(connection, cameraDao, InMemoryCameraListDao(), RecordingNestCameras(), mediaUrls, players, backgroundScope).start()
        settle()

        assertEquals(listOf(2), players.prepared)
        assertTrue(players.prefetched.isEmpty(), "preparing sends nothing and starts no stream")
    }

    @Test
    fun preparesNothingOnADeviceThatHasNeverSignedIn() = runTest {
        val h = Harness(this)
        settle()

        assertTrue(h.players.prepared.isEmpty())
    }

    @Test
    fun startsAtMostAScreenfulOfCameras() = runTest {
        val h = Harness(this)
        h.cache(serverUrl, *Array(6) { camera("cam$it") })

        h.connection.expectedConnection.value = ActiveConnection(serverUrl, null, ConnectionRoute.TAILSCALE)
        settle()

        assertEquals(4, h.players.prefetched.single().size)
    }

    @Test
    fun startsNothingForAServerWithNoCachedCameras() = runTest {
        val h = Harness(this)

        h.connection.expectedConnection.value = ActiveConnection(serverUrl, localUrl, ConnectionRoute.LOCAL_NETWORK)
        settle()

        assertTrue(h.players.prefetched.isEmpty())
    }

    @Test
    fun letsGoWhenTheSignInFails_butNotWhenItLands() = runTest {
        val h = Harness(this)
        h.cache(serverUrl, camera("driveway"))
        val expected = ActiveConnection(serverUrl, localUrl, ConnectionRoute.LOCAL_NETWORK)

        // Lands: connected first, then nothing expected any more. The cards take the players over.
        h.connection.expectedConnection.value = expected
        settle()
        h.connection.activeConnection.value = expected
        h.connection.expectedConnection.value = null
        settle()
        assertEquals(0, h.players.cancels)

        // A later sign-in that fails: nothing connected when the expectation goes.
        h.connection.activeConnection.value = null
        h.connection.expectedConnection.value = expected
        settle()
        h.connection.expectedConnection.value = null
        settle()
        assertEquals(1, h.players.cancels)
    }
}
