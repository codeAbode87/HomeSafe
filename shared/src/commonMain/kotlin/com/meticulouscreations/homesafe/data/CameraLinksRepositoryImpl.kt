package com.meticulouscreations.homesafe.data

import com.meticulouscreations.homesafe.domain.model.CameraLinks
import com.meticulouscreations.homesafe.domain.repository.CameraLinksRepository
import com.meticulouscreations.homesafe.domain.repository.ConnectionRepository
import com.meticulouscreations.homesafe.network.PushRelayApi
import dev.zacsweers.metro.AppScope
import dev.zacsweers.metro.ContributesBinding
import dev.zacsweers.metro.Inject
import dev.zacsweers.metro.Named
import dev.zacsweers.metro.SingleIn
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.update
import kotlinx.serialization.json.Json

/**
 * Kept per server, as the phantom spots are ([PhantomRepositoryImpl]), and saved on the device
 * ([store]) so a cold start groups the feed the way the notifications were grouped before the
 * relay has answered. A failure keeps what was known; a relay that predates links (404) answers
 * none, which is how the feed grouped before there were any.
 */
@Inject
@SingleIn(AppScope::class)
@ContributesBinding(AppScope::class)
class CameraLinksRepositoryImpl(
    private val relayApi: PushRelayApi,
    private val connectionRepository: ConnectionRepository,
    @Named(CAMERA_LINKS_STORE) private val store: ApiKeyStore,
) : CameraLinksRepository {

    private val byServer = MutableStateFlow(load())

    override val links: Flow<CameraLinks> =
        combine(connectionRepository.activeConnection, byServer) { connection, known ->
            connection?.let { known[it.serverUrl] }?.let(::CameraLinks) ?: CameraLinks.NONE
        }

    override suspend fun refresh(): Result<Unit> {
        val connection = connectionRepository.activeConnection.value ?: return Result.failure(notConnected())
        return relayApi.getCameraLinks(connection.activeUrl).map { groups ->
            byServer.update { it + (connection.serverUrl to groups) }
            save(byServer.value)
        }
    }

    private fun load(): Map<String, List<List<String>>> =
        store.string(KEY)?.let { runCatching { json.decodeFromString<Map<String, List<List<String>>>>(it) }.getOrNull() }.orEmpty()

    private fun save(known: Map<String, List<List<String>>>) {
        store.saveString(KEY, json.encodeToString(known))
    }

    private companion object {
        /** Every server's links, as one JSON object by server URL. */
        const val KEY = "camera_links"
        val json = Json { ignoreUnknownKeys = true }
    }
}
