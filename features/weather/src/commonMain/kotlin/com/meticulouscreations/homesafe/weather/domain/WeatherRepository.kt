package com.meticulouscreations.homesafe.weather.domain

import kotlinx.coroutines.flow.Flow

/**
 * Forecasts, air quality, alerts, place names and radar from public services that need no key
 * (see docs/weather.md for which and why). Everything a screen asks for more than once is
 * cached; a forecast is also kept on the device so the app opens on the last one it had.
 */
interface WeatherRepository {
    /** The forecast for [place], from the network unless one newer than [maxAgeSeconds] is in hand. */
    suspend fun report(place: Place, maxAgeSeconds: Long = 600): Result<WeatherReport>

    /** The last forecast fetched for [place], however old, or null: what to show while a new one loads. */
    suspend fun lastReport(place: Place): WeatherReport?

    /** Cities whose name starts with [query]. */
    suspend fun searchPlaces(query: String): Result<List<Place>>

    /** What the place at these coordinates is called ("Portland" and "OR"), or null where nobody could say. */
    suspend fun nameOf(latitude: Double, longitude: Double): Pair<String, String>?

    /** The radar loop covering the place at these coordinates. */
    suspend fun radar(latitude: Double, longitude: Double): Result<RadarTimeline>
}

/** The cities the household follows beside wherever the phone is, in the order they were arranged. */
interface WeatherPlacesRepository {
    fun observe(): Flow<List<Place>>

    suspend fun add(place: Place)

    suspend fun remove(id: String)

    /** Moves the place [id] to [toIndex] in the list. */
    suspend fun move(id: String, toIndex: Int)
}

interface WeatherPreferencesRepository {
    fun observe(): Flow<WeatherPreferences>

    suspend fun update(change: (WeatherPreferences) -> WeatherPreferences)
}

/**
 * The relay pushes "rain on the way" as well as the phone's own check announcing it, so each asks
 * before it says so (docs/weather.md). One shower is said once, by whichever got there first.
 */
interface WeatherSoonClaims {
    /** May this phone announce the shower [key]? Null when the relay can't say, which is no reason to stay quiet. */
    suspend fun claim(key: String): Claim?

    /** Not [granted]: the relay has told this phone of a shower, or is about to. */
    data class Claim(val granted: Boolean)

    /** No relay to ask. */
    object Never : WeatherSoonClaims {
        override suspend fun claim(key: String): Claim? = null
    }
}

/** Which weather notifications have gone out, so none is sent twice. */
interface WeatherNoticeLedger {
    /** Every key sent and when, with anything older than a few days forgotten. */
    suspend fun sent(nowEpochSeconds: Long): Map<String, Long>

    suspend fun record(key: String, atEpochSeconds: Long)
}
