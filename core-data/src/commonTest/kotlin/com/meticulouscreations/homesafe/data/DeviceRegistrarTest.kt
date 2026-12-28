package com.meticulouscreations.homesafe.data

import com.meticulouscreations.homesafe.domain.model.ActiveConnection
import com.meticulouscreations.homesafe.domain.model.AlertPreset
import com.meticulouscreations.homesafe.domain.model.AlertSettings
import com.meticulouscreations.homesafe.domain.model.AlertZone
import com.meticulouscreations.homesafe.domain.model.ConnectionRecord
import com.meticulouscreations.homesafe.domain.model.QuietHours
import com.meticulouscreations.homesafe.domain.model.SavedCredentials
import com.meticulouscreations.homesafe.domain.model.withPreset
import com.meticulouscreations.homesafe.domain.platform.DeviceInfo
import com.meticulouscreations.homesafe.domain.platform.NotificationMute
import com.meticulouscreations.homesafe.domain.platform.PushTokenProvider
import com.meticulouscreations.homesafe.domain.repository.ConnectionRepository
import com.meticulouscreations.homesafe.domain.repository.SettingsRepository
import com.meticulouscreations.homesafe.network.PushRelayApi
import com.meticulouscreations.homesafe.weather.domain.WeatherNoticePreferences
import com.meticulouscreations.homesafe.weather.domain.WeatherNoticeSettings
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.biometric_name_generic
import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.ktor.client.plugins.contentnegotiation.ContentNegotiation
import io.ktor.content.TextContent
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpStatusCode
import io.ktor.http.headersOf
import io.ktor.serialization.kotlinx.json.json
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.withContext
import kotlinx.coroutines.yield
import kotlinx.serialization.json.Json
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import kotlin.test.fail
import kotlin.time.Duration.Companion.seconds
import kotlin.time.TimeSource

/** Notifications switched on, as on any phone that gets alerts at all. */
private val ON = AlertSettings.DEFAULT.copy(pushNotificationsEnabled = true)

@OptIn(ExperimentalCoroutinesApi::class)
class DeviceRegistrarTest {

    private class FakeConnection(url: String?, recent: ConnectionRecord? = null) : ConnectionRepository {
        override val currentServerUrl = MutableStateFlow(url)
        override val activeConnection: StateFlow<ActiveConnection?> = MutableStateFlow(null)
        override val mostRecentConnection: Flow<ConnectionRecord?> = flowOf(recent)
        override val biometricLoginAvailable = false
        override val biometricDisplayName = Res.string.biometric_name_generic
        override fun hasSavedBiometricCredentials() = false
        override suspend fun connect(serverUrl: String, localUrl: String?, username: String, password: String) = fail("unused")
        override suspend fun signInWithBiometrics(onCredentialsUnlocked: () -> Unit) = fail("unused")
        override suspend fun saveBiometricCredentials(credentials: SavedCredentials) = fail("unused")
        override fun forgetBiometricCredentials() = Unit
        override fun onAppVisibilityChanged(visible: Boolean) = Unit
    }

    private class FakeSettings : SettingsRepository {
        val settings = MutableStateFlow(ON)
        override fun observeSettings(): Flow<AlertSettings> = settings
        override suspend fun updateSettings(settings: AlertSettings) {
            this.settings.value = settings
        }
    }

    private class FakeTokens(private val value: String?) : PushTokenProvider {
        override val isSupported = value != null
        override suspend fun token() = value
    }

    private class FakeInfo(
        override val platform: String,
        override val name: String,
        override val build: String,
        override val hardwareId: String = "a1b2c3",
        override val emulator: Boolean = false,
    ) : DeviceInfo {
        override val appVersion = "1.0 (1)"
    }

    /** The weather's notification switches, in memory. */
    private class FakeWeatherNotices : WeatherNoticePreferences {
        val settings = MutableStateFlow(WeatherNoticeSettings())

        override fun observe(): Flow<WeatherNoticeSettings> = settings

        override suspend fun update(change: (WeatherNoticeSettings) -> WeatherNoticeSettings) {
            settings.value = change(settings.value)
        }
    }

    /** "Mute all notifications", in memory. */
    private class FakeMute : NotificationMute {
        override val muted = MutableStateFlow(false)

        override fun setMuted(muted: Boolean) {
            this.muted.value = muted
        }
    }

    private class Harness(scope: TestScope, connection: ConnectionRepository, token: String? = "fcm-1", info: DeviceInfo = FakeInfo("android", "Google Pixel", "release")) {
        val posts = mutableListOf<String>()
        val authorizations = mutableListOf<String?>()

        /** False while the relay is down: every registration fails. */
        var relayUp = true
        private val engine = MockEngine { req ->
            check(req.url.encodedPath == "/devices") { req.url.encodedPath }
            posts += (req.body as TextContent).text
            authorizations += req.headers[HttpHeaders.Authorization]
            if (!relayUp) return@MockEngine respond("", HttpStatusCode.BadGateway)
            respond("""{"ok":true,"device_id":"ignored","secret":"secret-${posts.size}"}""", HttpStatusCode.OK, headersOf(HttpHeaders.ContentType, "application/json"))
        }
        private val client = HttpClient(engine) { install(ContentNegotiation) { json(Json { ignoreUnknownKeys = true }) } }
        val dao = InMemorySettingsDao()
        val identity = DeviceIdentityStore(dao)
        val settings = FakeSettings()
        val mute = FakeMute()
        val weather = FakeWeatherNotices()
        val registrar = DeviceRegistrar(PushRelayApi(client), identity, FakeTokens(token), info, connection, settings, scope.backgroundScope, mute, weather)
    }

    /**
     * Lets what the harness launched on `backgroundScope` run: with this coroutines-test version
     * `advanceUntilIdle()` drives only the foreground, while yielding (and a real hop, for the
     * mock HTTP engine) hands the scheduler to background work too.
     */
    private suspend fun settle() {
        repeat(5) {
            repeat(20) { yield() }
            withContext(Dispatchers.Default) { delay(10) }
        }
        repeat(20) { yield() }
    }

    /**
     * Polls until [ready] holds (up to 5s of wall time), giving the mock HTTP engine and
     * `backgroundScope` room to finish even on a busy CI runner.
     */
    private suspend fun settleUntil(ready: suspend () -> Boolean) {
        val mark = TimeSource.Monotonic.markNow()
        var step = 0
        while (!ready() && mark.elapsedNow() < 5.seconds) {
            repeat(10) { yield() }
            withContext(Dispatchers.Default) { delay(if (step < 20) 2L else 10L) }
            step++
        }
        repeat(10) { yield() }
    }

    @Test
    fun registersOnceAServerIsActiveAndKeepsTheSecret() = runTest {
        val connection = FakeConnection(url = null)
        val h = Harness(this, connection)
        h.registrar.start()
        settle()
        assertTrue(h.posts.isEmpty(), "signed out: nothing to register with")

        connection.currentServerUrl.value = "http://192.168.68.55:8971"
        settleUntil { h.posts.size == 1 && h.dao.getDeviceIdentity()?.secret != null }
        val body = h.posts.single()
        val id = h.dao.getDeviceIdentity()!!.deviceId
        assertTrue(""""device_id":"$id"""" in body, body)
        assertTrue(""""token":"fcm-1"""" in body, body)
        assertTrue(""""platform":"android"""" in body && """"name":"Google Pixel"""" in body && """"build":"release"""" in body, body)
        assertEquals(null, h.authorizations.single(), "first time: the session cookie")
        assertEquals("secret-1", h.dao.getDeviceIdentity()!!.secret)
    }

    @Test
    fun reRegistersWhenThePreferenceOrTheRouteChangesBearingItsSecret() = runTest {
        val connection = FakeConnection(url = "http://192.168.68.55:8971")
        val h = Harness(this, connection)
        h.registrar.start()
        settleUntil { h.posts.size == 1 && h.dao.getDeviceIdentity()?.secret != null }
        assertEquals(1, h.posts.size)

        h.settings.settings.value = ON.copy(quietFamiliarPeople = true)
        settleUntil { h.posts.size == 2 }
        assertEquals(2, h.posts.size)
        assertTrue(""""quiet_familiar":true""" in h.posts[1], h.posts[1])
        assertEquals("Bearer secret-1", h.authorizations[1], "from now on the secret proves who we are")

        connection.currentServerUrl.value = "http://100.99.163.71:8971"
        settleUntil { h.posts.size == 3 }
        assertEquals(3, h.posts.size, "LAN -> Tailscale flip: the relay is the same box, but say so on the new address")
    }

    @Test
    fun quietHoursAndOnlyAwayAreToldToTheRelayButZoneRulesAreNot() = runTest {
        val h = Harness(this, FakeConnection(url = "http://192.168.68.55:8971"))
        h.registrar.start()
        settleUntil { h.posts.size == 1 }
        val first = h.posts.single()
        assertTrue("quiet_start" !in first && "only_away" !in first, "off: nothing to say, and an older relay reads that as off too")
        assertTrue(""""tz":""" in first && """"utc_offset":""" in first, first)

        h.settings.settings.value = ON.copy(quietHours = QuietHours(enabled = true, startMinute = 22 * 60, endMinute = 7 * 60))
        settleUntil { h.posts.size == 2 }
        assertEquals(2, h.posts.size)
        assertTrue(""""quiet_start":1320""" in h.posts[1] && """"quiet_end":420""" in h.posts[1], h.posts[1])

        h.settings.settings.value = h.settings.settings.value.copy(onlyWhenAway = true)
        settleUntil { h.posts.size == 3 }
        assertEquals(3, h.posts.size)
        assertTrue(""""only_away":true""" in h.posts[2], h.posts[2])

        h.settings.settings.value = h.settings.settings.value.withPreset(AlertPreset.PEOPLE_ONLY, listOf(AlertZone("amcrest_1", null)))
        settle()
        assertEquals(3, h.posts.size, "the relay doesn't apply zone rules, so a rule change isn't news to it")

        h.settings.settings.value = h.settings.settings.value.copy(quietHours = QuietHours(enabled = false, startMinute = 22 * 60, endMinute = 7 * 60))
        settleUntil { h.posts.size == 4 }
        assertEquals(4, h.posts.size)
        assertTrue("quiet_start" !in h.posts[3], "switched off: the window is kept on the phone, not sent")
    }

    @Test
    fun theNotificationsSwitchOffTakesTheTokenOffTheRelayAndOnPutsItBack() = runTest {
        val h = Harness(this, FakeConnection("http://192.168.68.55:8971"))
        h.registrar.start()
        settleUntil { h.registrar.pushRegistered.value }
        assertTrue(h.registrar.pushRegistered.value)

        h.settings.settings.value = ON.copy(pushNotificationsEnabled = false)
        settleUntil { h.posts.size == 2 && !h.registrar.pushRegistered.value }
        assertEquals(2, h.posts.size)
        assertTrue(""""token":null""" in h.posts[1], "off: the relay keeps this install but has nowhere to push")
        assertFalse(h.registrar.pushRegistered.value, "so the in-app poller isn't told the relay has it covered")

        h.settings.settings.value = ON
        settleUntil { h.posts.size == 3 && h.registrar.pushRegistered.value }
        assertEquals(3, h.posts.size)
        assertTrue(""""token":"fcm-1"""" in h.posts[2], h.posts[2])
        assertTrue(h.registrar.pushRegistered.value)
    }

    @Test
    fun mutingEverythingTakesTheTokenOffTheRelayWhateverTheCamerasSwitchSays() = runTest {
        val h = Harness(this, FakeConnection("http://192.168.68.55:8971"))
        h.registrar.start()
        settleUntil { h.registrar.pushRegistered.value }
        assertTrue(h.registrar.pushRegistered.value)

        h.mute.setMuted(true)
        settleUntil { h.posts.size == 2 && !h.registrar.pushRegistered.value }
        assertEquals(2, h.posts.size)
        assertTrue(""""token":null""" in h.posts[1], "muted: the relay keeps this install but pushes it nothing, of any kind")
        assertFalse(h.registrar.pushRegistered.value)

        h.mute.setMuted(false)
        settleUntil { h.posts.size == 3 && h.registrar.pushRegistered.value }
        assertEquals(3, h.posts.size)
        assertTrue(""""token":"fcm-1"""" in h.posts[2], h.posts[2])
        assertTrue(h.registrar.pushRegistered.value)
    }

    @Test
    fun theRelayIsToldWhetherRainOnTheWayIsWantedAndNotOfTheOtherWeatherSwitches() = runTest {
        val h = Harness(this, FakeConnection(url = "http://192.168.68.55:8971"))
        h.registrar.start()
        settleUntil { h.posts.size == 1 }
        assertTrue(""""rain_soon":true""" in h.posts.single(), h.posts.single())

        h.weather.settings.value = WeatherNoticeSettings(dailyOutlook = false, severeAlerts = false)
        settle()
        assertEquals(1, h.posts.size, "nothing the relay goes by has changed")

        h.weather.settings.value = WeatherNoticeSettings(precipitationSoon = false)
        settleUntil { h.posts.size == 2 }
        assertEquals(2, h.posts.size)
        assertFalse(""""rain_soon":true""" in h.posts[1], h.posts[1])

        h.weather.settings.value = WeatherNoticeSettings()
        settleUntil { h.posts.size == 3 }
        assertTrue(""""rain_soon":true""" in h.posts[2], h.posts[2])

        h.weather.settings.value = WeatherNoticeSettings(enabled = false)
        settleUntil { h.posts.size == 4 }
        assertFalse(""""rain_soon":true""" in h.posts[3], h.posts[3])
    }

    @Test
    fun registrationSaysWhichPhoneThisIsSoTheRelayCanTellAReinstallFromASecondPhone() = runTest {
        val h = Harness(this, FakeConnection("http://192.168.68.55:8971"), info = FakeInfo("android", "Google Pixel", "release", emulator = true))
        h.registrar.start()
        settleUntil { h.posts.size == 1 }
        val body = h.posts.single()
        assertTrue(""""hardware_id":"a1b2c3"""" in body, body)
        assertTrue(""""emulator":true""" in body, body)
    }

    @Test
    fun anIphoneRegistersWithoutAPushToken() = runTest {
        val h = Harness(this, FakeConnection("http://192.168.68.55:8971"), token = null, info = FakeInfo("ios", "Apple iPhone", "debug"))
        h.registrar.start()
        settleUntil { h.posts.size == 1 }
        val body = h.posts.single()
        assertTrue(""""token":null""" in body, body)
        assertTrue(""""platform":"ios"""" in body, body)
        assertFalse(h.registrar.pushRegistered.value, "registered, but with nothing to push to")
    }

    @Test
    fun pushIsOnlyRegisteredOnceTheRelayHasTakenTheToken() = runTest {
        val connection = FakeConnection("http://192.168.68.55:8971")
        val h = Harness(this, connection)
        h.relayUp = false
        h.registrar.start()
        settleUntil { h.posts.size == 1 }
        assertEquals(1, h.posts.size)
        assertFalse(h.registrar.pushRegistered.value, "the relay never took it, so no push will come")

        h.relayUp = true
        connection.currentServerUrl.value = "http://100.99.163.71:8971"
        settleUntil { h.registrar.pushRegistered.value }
        assertTrue(h.registrar.pushRegistered.value)

        h.relayUp = false
        connection.currentServerUrl.value = "http://192.168.68.55:8971"
        settleUntil { h.posts.size == 3 }
        assertTrue(h.registrar.pushRegistered.value, "a failed re-registration: the relay still has the token")
    }

    @Test
    fun aRotatedTokenIsPushedToTheLastKnownServerEvenWithNoSession() = runTest {
        val recent = ConnectionRecord("http://100.99.163.71:8971", "http://192.168.68.55:8971", 0)
        val h = Harness(this, FakeConnection(url = null, recent = recent))
        h.identity.saveSecret("old-secret")
        val result = h.registrar.onPushTokenChanged("fcm-2")
        assertTrue(result.isSuccess, result.toString())
        assertTrue(""""token":"fcm-2"""" in h.posts.single(), h.posts.single())
        assertEquals("Bearer old-secret", h.authorizations.single())
        assertEquals("secret-1", h.dao.getDeviceIdentity()!!.secret)
    }
}
