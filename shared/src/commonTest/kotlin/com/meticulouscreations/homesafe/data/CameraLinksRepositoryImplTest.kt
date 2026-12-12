package com.meticulouscreations.homesafe.data

import com.meticulouscreations.homesafe.domain.model.ActiveConnection
import com.meticulouscreations.homesafe.domain.model.CameraLinks
import com.meticulouscreations.homesafe.domain.model.ConnectionRecord
import com.meticulouscreations.homesafe.domain.model.ConnectionRoute
import com.meticulouscreations.homesafe.domain.model.SavedCredentials
import com.meticulouscreations.homesafe.domain.repository.ConnectionRepository
import com.meticulouscreations.homesafe.network.PushRelayApi
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.biometric_name_generic
import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.ktor.client.plugins.contentnegotiation.ContentNegotiation
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpStatusCode
import io.ktor.http.headersOf
import io.ktor.serialization.kotlinx.json.json
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue
import kotlin.test.fail

/** The relay's linked cameras: asked for, kept per server, and remembered for a cold start. */
class CameraLinksRepositoryImplTest {

    private class FakeConnection(url: String?) : ConnectionRepository {
        override val currentServerUrl = MutableStateFlow(url)
        override val activeConnection = MutableStateFlow(url?.let { ActiveConnection(it, null, ConnectionRoute.TAILSCALE) })
        override val mostRecentConnection: Flow<ConnectionRecord?> = flowOf(null)
        override val biometricLoginAvailable = false
        override val biometricDisplayName = Res.string.biometric_name_generic
        override fun hasSavedBiometricCredentials() = false
        override suspend fun connect(serverUrl: String, localUrl: String?, username: String, password: String) = fail("unused")
        override suspend fun signInWithBiometrics(onCredentialsUnlocked: () -> Unit) = fail("unused")
        override suspend fun saveBiometricCredentials(credentials: SavedCredentials) = fail("unused")
        override fun forgetBiometricCredentials() = Unit
        override fun onAppVisibilityChanged(visible: Boolean) = Unit
    }

    private val server = "http://frigate.test:8971"

    private fun relay(status: HttpStatusCode, body: String = ""): Pair<PushRelayApi, MutableList<String>> {
        val asked = mutableListOf<String>()
        val engine = MockEngine { request ->
            asked += request.url.toString()
            respond(body, status, headersOf(HttpHeaders.ContentType, "application/json"))
        }
        return PushRelayApi(HttpClient(engine) { install(ContentNegotiation) { json(Json { ignoreUnknownKeys = true }) } }) to asked
    }

    @Test
    fun theRelaysGroupsAreTheLinksAndOutliveTheProcess() = runTest {
        val store = InMemoryApiKeyStore()
        val (api, asked) = relay(HttpStatusCode.OK, """{"groups": [["hikvision_1", "amcrest_1"], ["solo"]]}""")
        val repository = CameraLinksRepositoryImpl(api, FakeConnection(server), store)
        assertEquals(CameraLinks.NONE, repository.links.first(), "nothing known yet")
        assertTrue(repository.refresh().isSuccess)
        assertEquals(listOf("http://frigate.test:8787/cameras/links"), asked)
        val expected = CameraLinks(listOf(listOf("hikvision_1", "amcrest_1")))
        assertEquals(expected, repository.links.first(), "a group of one links nothing")

        // A cold start: a new repository on the same store knows them before the relay answers.
        val (offline, _) = relay(HttpStatusCode.BadGateway)
        val again = CameraLinksRepositoryImpl(offline, FakeConnection(server), store)
        assertEquals(expected, again.links.first())
        assertTrue(again.refresh().isFailure)
        assertEquals(expected, again.links.first(), "a failure keeps what was known")
        assertEquals(CameraLinks.NONE, CameraLinksRepositoryImpl(offline, FakeConnection("http://other.test:8971"), store).links.first(), "another server's are not this one's")
    }

    @Test
    fun aRelayFromBeforeLinksAnswersNone() = runTest {
        val store = InMemoryApiKeyStore()
        val (api, _) = relay(HttpStatusCode.OK, """{"groups": [["hikvision_1", "amcrest_1"]]}""")
        CameraLinksRepositoryImpl(api, FakeConnection(server), store).refresh()
        val (old, _) = relay(HttpStatusCode.NotFound, """{"detail": "Not Found"}""")
        val repository = CameraLinksRepositoryImpl(old, FakeConnection(server), store)
        assertTrue(repository.refresh().isSuccess)
        assertEquals(CameraLinks.NONE, repository.links.first())
    }
}
