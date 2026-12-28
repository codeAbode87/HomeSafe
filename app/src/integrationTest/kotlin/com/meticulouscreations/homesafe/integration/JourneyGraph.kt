package com.meticulouscreations.homesafe.integration

import com.meticulouscreations.homesafe.PlatformContext
import com.meticulouscreations.homesafe.assistant.ASSISTANT_CLIENT
import com.meticulouscreations.homesafe.di.AppGraph
import com.meticulouscreations.homesafe.fakefrigate.FakeFrigateServer
import com.meticulouscreations.homesafe.fakefrigate.FakeRelayServer
import com.meticulouscreations.homesafe.finance.data.PUBLIC_DATA_CLIENT
import com.meticulouscreations.homesafe.maps.MAPS_CLIENT
import com.meticulouscreations.homesafe.weather.data.WEATHER_CLIENT
import dev.zacsweers.metro.AppScope
import dev.zacsweers.metro.DependencyGraph
import dev.zacsweers.metro.Named
import dev.zacsweers.metro.Provides
import dev.zacsweers.metro.createGraphFactory
import io.ktor.client.HttpClient
import io.ktor.client.request.HttpRequestPipeline
import io.ktor.http.URLProtocol
import io.ktor.http.encodedPath
import kotlinx.coroutines.CoroutineScope
import java.io.IOException

/** Expose the same singleton clients the drawer uses so even its background refreshes stay offline. */
@DependencyGraph(AppScope::class)
internal interface JourneyGraph : AppGraph {
    /** The app's own scope, which nothing ends in a running app; a journey ends it with its graph. */
    val appScope: CoroutineScope

    @Named(ASSISTANT_CLIENT)
    val assistantClient: HttpClient

    @Named(PUBLIC_DATA_CLIENT)
    val markets: HttpClient

    @Named(WEATHER_CLIENT)
    val weather: HttpClient

    @Named(MAPS_CLIENT)
    val maps: HttpClient

    @DependencyGraph.Factory
    fun interface Factory {
        fun create(@Provides platformContext: PlatformContext): JourneyGraph
    }
}

internal fun journeyGraph(server: FakeFrigateServer): JourneyGraph {
    val graph = createGraphFactory<JourneyGraph.Factory>().create(testPlatformContext())
    val relayPort = server.relay?.port
    for (client in listOf(graph.httpClient, graph.markets, graph.weather, graph.maps, graph.assistantClient)) {
        client.requestPipeline.intercept(HttpRequestPipeline.Before) {
            val url = context.url
            val forecast = url.host in setOf("geocoding-api.open-meteo.com", "api.open-meteo.com")
            val radar = url.host == "mesonet.agron.iastate.edu" && url.encodedPath.endsWith("/lcref.json")
            if (client === graph.weather && (forecast || radar)) {
                url.protocol = URLProtocol.HTTP
                url.host = "127.0.0.1"
                url.port = server.port
                return@intercept
            }
            if (url.host != "127.0.0.1" && url.host != "localhost") throw IOException("Offline in a journey")
            // Each shard owns its relay. Only translate the port the app actually targets.
            if (url.port == FakeRelayServer.RELAY_PORT) {
                url.port = relayPort ?: throw IOException("No relay in this journey")
            }
        }
    }
    return graph
}
