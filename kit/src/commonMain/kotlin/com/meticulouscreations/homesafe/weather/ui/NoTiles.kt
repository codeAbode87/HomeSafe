package com.meticulouscreations.homesafe.weather.ui

import androidx.compose.ui.graphics.ImageBitmap
import com.meticulouscreations.homesafe.weather.data.MapTileSource
import com.meticulouscreations.homesafe.weather.data.RadarColorTable
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/** A map with no tiles to give: what a preview draws its radar screen from. */
object NoTiles : MapTileSource {
    override val arrivals: StateFlow<Int> = MutableStateFlow(0)

    override fun image(url: String): ImageBitmap? = null

    override fun request(urls: Collection<String>, scope: CoroutineScope, keep: Boolean, radar: RadarColorTable?) = Unit
}
