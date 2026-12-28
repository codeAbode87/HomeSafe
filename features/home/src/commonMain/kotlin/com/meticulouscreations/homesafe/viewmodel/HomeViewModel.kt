package com.meticulouscreations.homesafe.viewmodel

import androidx.compose.runtime.Immutable
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.meticulouscreations.homesafe.domain.model.Camera
import com.meticulouscreations.homesafe.domain.model.CameraCrop
import com.meticulouscreations.homesafe.domain.model.CameraLayout
import com.meticulouscreations.homesafe.domain.model.CameraOrientation
import com.meticulouscreations.homesafe.domain.model.CameraPlacement
import com.meticulouscreations.homesafe.domain.model.CameraSource
import com.meticulouscreations.homesafe.domain.model.Door
import com.meticulouscreations.homesafe.domain.model.HouseholdCar
import com.meticulouscreations.homesafe.domain.model.VideoFit
import com.meticulouscreations.homesafe.domain.model.camerasWithNest
import com.meticulouscreations.homesafe.domain.usecase.GetCameraSnapshotUrlUseCase
import com.meticulouscreations.homesafe.domain.usecase.GetLiveStillUrlUseCase
import com.meticulouscreations.homesafe.domain.usecase.GetLiveStreamUrlUseCase
import com.meticulouscreations.homesafe.domain.usecase.GetLiveWebRtcSignalingUrlUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObserveCameraLayoutsUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObserveCamerasUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObserveCarsUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObserveCurrentServerUrlUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObserveDoorsUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObserveHouseholdPresenceUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObserveNestCamerasUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObservePlaybackPreferencesUseCase
import com.meticulouscreations.homesafe.domain.usecase.ReconnectToServerUseCase
import com.meticulouscreations.homesafe.domain.usecase.RefreshCarsUseCase
import com.meticulouscreations.homesafe.domain.usecase.RefreshDoorsUseCase
import com.meticulouscreations.homesafe.domain.usecase.RefreshHouseholdPresenceUseCase
import com.meticulouscreations.homesafe.domain.usecase.RefreshNestCamerasUseCase
import com.meticulouscreations.homesafe.domain.usecase.SaveCameraOrderUseCase
import com.meticulouscreations.homesafe.domain.usecase.SetAwayUseCase
import com.meticulouscreations.homesafe.domain.usecase.SetCameraHiddenUseCase
import com.meticulouscreations.homesafe.domain.usecase.SetCameraOrientationUseCase
import com.meticulouscreations.homesafe.domain.usecase.WakeNestCamerasUseCase
import dev.zacsweers.metro.AppScope
import dev.zacsweers.metro.ContributesIntoMap
import dev.zacsweers.metro.Inject
import dev.zacsweers.metrox.viewmodel.ViewModelKey
import kotlinx.coroutines.Job
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.flow.onStart
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

/**
 * A camera plus what its grid card needs to play it. [streamUrl] and [posterUrl] are null while
 * disconnected or while the camera is disabled on the server — the card shows a placeholder then.
 * A Nest camera's [posterUrl] is a still of its card's stream, shown only from what this device
 * kept ([posterIsLastSeen], see `LastSeenStill`): asking go2rtc for one as the card appears would
 * mean waiting on Google for it, as long as for the video.
 */
@Immutable
data class CameraTile(
    val camera: Camera,
    val streamUrl: String?,
    val posterUrl: String?,
    /** Where the card's player can negotiate WebRTC for the same stream; null wherever [streamUrl] is. */
    val webRtcSignalingUrl: String? = null,
    /** How the video sits in the card when it isn't 16:9 (see `ShapedVideo`): null stretches it, as every Frigate camera does. */
    val videoFit: VideoFit? = null,
    /** Which way up to draw the picture: upright for a camera mounted level. */
    val orientation: CameraOrientation = CameraOrientation.UPRIGHT,
    /** How much of the picture to show: the whole of it until the camera has been framed. */
    val crop: CameraCrop = CameraCrop.WHOLE,
    /** [posterUrl] is a last-seen still, taken by the card once its video plays, rather than Frigate's live snapshot. */
    val posterIsLastSeen: Boolean = false,
    /** Left off the Home page: its card shows only in Arrange mode, where it is brought back (see [onHome]). */
    val hidden: Boolean = false,
)

/**
 * The cards the Home page shows of one list: the cameras not [CameraTile.hidden], or, while
 * [arranging], every one of them, so a hidden camera can be put back.
 */
internal fun List<CameraTile>.onHome(arranging: Boolean): List<CameraTile> = if (arranging) this else filterNot { it.hidden }

/** Whether these camera names, in this order, are the positions [layouts] has saved for them. */
private fun List<String>.isSavedIn(layouts: Map<String, CameraLayout>): Boolean =
    withIndex().all { (position, name) -> layouts[name]?.position == position }

/**
 * [cameras] (one list's) in the order the Home page shows them: Arrange mode's [draft] while one
 * is under way, otherwise each camera's saved position, and those never arranged after the rest,
 * as they came.
 */
internal fun arrangedCameras(cameras: List<Camera>, layouts: Map<String, CameraLayout>, draft: List<String>?): List<Camera> {
    val rank: (Camera) -> Int? = if (draft != null) {
        { camera -> draft.indexOf(camera.name).takeIf { it >= 0 } }
    } else {
        { camera -> layouts[camera.name]?.position }
    }
    return cameras.sortedWith(compareBy(nullsLast()) { camera: Camera -> rank(camera) })
}

@Inject
@ViewModelKey
@ContributesIntoMap(AppScope::class)
class HomeViewModel(
    observeCamerasUseCase: ObserveCamerasUseCase,
    observeNestCamerasUseCase: ObserveNestCamerasUseCase,
    observeCurrentServerUrlUseCase: ObserveCurrentServerUrlUseCase,
    observePlaybackPreferencesUseCase: ObservePlaybackPreferencesUseCase,
    private val getLiveStreamUrlUseCase: GetLiveStreamUrlUseCase,
    private val getLiveWebRtcSignalingUrlUseCase: GetLiveWebRtcSignalingUrlUseCase,
    private val getCameraSnapshotUrlUseCase: GetCameraSnapshotUrlUseCase,
    private val getLiveStillUrlUseCase: GetLiveStillUrlUseCase,
    observeHouseholdPresenceUseCase: ObserveHouseholdPresenceUseCase,
    observeDoorsUseCase: ObserveDoorsUseCase,
    private val refreshDoorsUseCase: RefreshDoorsUseCase,
    observeCarsUseCase: ObserveCarsUseCase,
    private val refreshCarsUseCase: RefreshCarsUseCase,
    private val setAwayUseCase: SetAwayUseCase,
    private val reconnectToServerUseCase: ReconnectToServerUseCase,
    private val refreshHouseholdPresenceUseCase: RefreshHouseholdPresenceUseCase,
    private val refreshNestCamerasUseCase: RefreshNestCamerasUseCase,
    private val wakeNestCamerasUseCase: WakeNestCamerasUseCase,
    observeCameraLayoutsUseCase: ObserveCameraLayoutsUseCase,
    private val saveCameraOrderUseCase: SaveCameraOrderUseCase,
    private val setCameraOrientationUseCase: SetCameraOrientationUseCase,
    private val setCameraHiddenUseCase: SetCameraHiddenUseCase,
) : ViewModel() {

    private val _refreshing = MutableStateFlow(false)

    /** The pull's work, which can outlast the band (see [refresh]); what stops two running at once. */
    private var refreshWork: Job? = null

    /** True while a pull to refresh is running — what keeps the band open over the list. */
    val refreshing: StateFlow<Boolean> = _refreshing.asStateFlow()

    private val _reconnectRequests = MutableStateFlow(0)

    /**
     * Goes up by one on every pull to refresh; each camera card hands it to its player, which
     * takes the change as a request to reconnect if its picture isn't moving (see
     * `CameraStreamPlayer`'s `reconnectRequests`). A count rather than an event so a card
     * composed later can tell an old request from a new one.
     */
    val reconnectRequests: StateFlow<Int> = _reconnectRequests.asStateFlow()

    /** Away mode banner: true while the relay says nobody is home. Collecting it keeps presence polled. */
    val everyoneAway: StateFlow<Boolean> = observeHouseholdPresenceUseCase()
        .map { it.everyoneAway }
        .stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), false)

    /**
     * The door sensors, for the strip under the away banner: each door and whether it's open.
     * Empty with no sensors (or a relay from before them), and the strip is then not drawn.
     * Collecting it keeps the doors polled while the Home tab is up.
     */
    val doors: StateFlow<List<Door>> = observeDoorsUseCase()
        .map { it.doors }
        .stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    /**
     * The household's Teslas, for the pills that open the cars' map: each one's name and where it
     * is. Empty without any (or from a relay from before them), and the row is then not drawn.
     * Collecting it keeps them read while the Home tab is up.
     */
    val cars: StateFlow<List<HouseholdCar>> = observeCarsUseCase()
        .map { it.orEmpty() }
        .stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    /**
     * The page's pull to refresh. Every camera without moving video is told to reconnect now
     * rather than when its back-off says ([reconnectRequests]), and everything the page reads is
     * asked for again: the route, the session and the camera list ([ReconnectToServerUseCase]),
     * the indoor cameras, who is home, and the cars in view.
     *
     * The band stays up while that runs, for at least [MIN_REFRESH_MS] (one sweep of its scan, so
     * a fast answer still reads as one) and at most [MAX_REFRESH_MS]: a server that isn't
     * answering shouldn't hold it open through every timeout on the way, so past that it closes
     * and whatever is still running carries on behind it. Until that work has finished, another
     * pull is ignored — the band closing is not the refresh finishing.
     */
    fun refresh() {
        if (_refreshing.value || refreshWork?.isActive == true) return
        _refreshing.value = true
        _reconnectRequests.update { it + 1 }
        val work = viewModelScope.launch {
            // The route first: presence and the doors' and cars' polls read the address in use when
            // they start, and after leaving the house that is a dead LAN address until this moves it.
            reconnectToServerUseCase()
            coroutineScope {
                launch { refreshHouseholdPresenceUseCase() }
                launch { refreshNestCamerasUseCase() }
                launch { refreshDoorsUseCase() }
                launch { refreshCarsUseCase() }
            }
        }
        refreshWork = work
        viewModelScope.launch {
            try {
                coroutineScope {
                    launch { delay(MIN_REFRESH_MS) }
                    withTimeoutOrNull(MAX_REFRESH_MS) { work.join() }
                }
            } finally {
                _refreshing.value = false
            }
        }
    }

    /** "I'm back": marks this phone home, which ends away mode for the household. Failures leave the banner up. */
    fun markBack() {
        viewModelScope.launch { setAwayUseCase(false) }
    }

    /** Arrange mode's moves not yet saved, by list: the order being dragged into. */
    private val orderDrafts = MutableStateFlow<Map<CameraPlacement, List<String>>>(emptyMap())

    /** Quarter turns asked for and not yet read back, by camera, so the picture turns the moment the button is pressed. */
    private val orientationDrafts = MutableStateFlow<Map<String, CameraOrientation>>(emptyMap())

    /** Cameras hidden or shown and not yet read back, so the card dims or brightens the moment it is pressed. */
    private val hiddenDrafts = MutableStateFlow<Map<String, Boolean>>(emptyMap())

    /**
     * The saved layouts as they are read back. A draft (above) is dropped only once these show it
     * saved, never merely when its write returns: the write landing and the read coming back are
     * not the same moment, and dropping it in between would flick the card or picture back to how
     * it was. A draft that has moved on since (a newer drag or tilt) is kept.
     */
    private val savedLayouts: StateFlow<Map<String, CameraLayout>> = observeCameraLayoutsUseCase()
        .onEach { layouts ->
            orderDrafts.update { drafts -> drafts.filterValues { order -> !order.isSavedIn(layouts) } }
            orientationDrafts.update { drafts -> drafts.filter { (name, orientation) -> layouts[name]?.orientation != orientation } }
            hiddenDrafts.update { drafts -> drafts.filter { (name, hidden) -> (layouts[name]?.hidden ?: false) != hidden } }
        }
        .stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyMap())

    /** The saved layouts with Arrange mode's unsaved changes over them. Opens empty rather than holding the cameras back. */
    private val arrangement: StateFlow<Arrangement> = combine(
        savedLayouts,
        orderDrafts,
        orientationDrafts,
        hiddenDrafts,
        ::Arrangement,
    ).stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), Arrangement(emptyMap(), emptyMap(), emptyMap(), emptyMap()))

    /** How the Nest cameras' pictures sit in their cards: the saved choice, whole until it is read. */
    private val nestFit: Flow<VideoFit> = observePlaybackPreferencesUseCase().map { it.nestFit }.onStart { emit(VideoFit.Fit) }.distinctUntilChanged()

    /**
     * Every camera, Frigate's and Nest's, as one list ([camerasWithNest]): a Frigate camera
     * reading a Nest stream takes that Nest camera's place. Null until both the Frigate camera
     * cache and the device's record of the Nest cameras have been read (a few milliseconds
     * each), so a Nest camera Frigate plays never shows in the wrong list on the way in. Shared,
     * so the two lists built from it read them once.
     */
    private val allCameras: StateFlow<List<Camera>?> = combine(
        observeCamerasUseCase(),
        observeNestCamerasUseCase(),
    ) { frigate, nest ->
        nest?.let { camerasWithNest(frigate, it) }
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), null)

    /**
     * The outdoor cameras: Frigate's, then any Nest camera outside (a doorbell). Null until the
     * first reads land ([allCameras]), so the screen can tell "not loaded yet" from "this server
     * has no cameras" and never flashes the empty-state message on the way in. URLs are built
     * here, not in the card, so a LAN/Tailscale route flip re-points every player at once.
     */
    val cameras: StateFlow<List<CameraTile>?> = combine(
        allCameras,
        observeCurrentServerUrlUseCase(),
        nestFit,
        arrangement,
    ) { all, serverUrl, fit, arrangement ->
        all?.filter { it.placement == CameraPlacement.Outdoor }
            ?.let { arrangement.arranged(it, CameraPlacement.Outdoor) }
            ?.map { camera -> tile(camera, serverUrl, fit, arrangement) }
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), null)

    private val _placement = MutableStateFlow(CameraPlacement.Outdoor)

    /**
     * Which cameras the page is showing: the outdoor ones until the viewer switches.
     * Kept here rather than in the screen so it lasts while the page is away (a camera opened
     * from it, another tab) but not past the app's process: every launch opens outdoors.
     */
    val placement: StateFlow<CameraPlacement> = _placement.asStateFlow()

    fun showPlacement(placement: CameraPlacement) {
        // The server has let the indoor cameras go if Home has been open a while on the outdoor ones.
        if (placement == CameraPlacement.Indoor) viewModelScope.launch { wakeNestCamerasUseCase() }
        _placement.value = placement
    }

    /** The indoor (Nest) cameras' cards, Frigate's or not; null until [allCameras] has been read. */
    val indoorCameras: StateFlow<List<CameraTile>?> = combine(
        allCameras,
        observeCurrentServerUrlUseCase(),
        nestFit,
        arrangement,
    ) { all, serverUrl, fit, arrangement ->
        all?.filter { it.placement == CameraPlacement.Indoor }
            ?.let { arrangement.arranged(it, CameraPlacement.Indoor) }
            ?.map { camera -> tile(camera, serverUrl, fit, arrangement) }
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), null)

    private val _arranging = MutableStateFlow(false)

    /**
     * Arrange mode: the cards can be dragged into a new order, turned the right way up, and hidden
     * from the page or brought back, and a tap opens a card's framing editor
     * (`CameraFramingViewModel`). Saved as it goes (each drop, each turn, each hide), so leaving it
     * any way loses nothing. Hidden cameras are in the lists throughout, marked
     * ([CameraTile.hidden]); the page leaves them out except here ([onHome]).
     */
    val arranging: StateFlow<Boolean> = _arranging.asStateFlow()

    fun startArranging() {
        _arranging.value = true
    }

    fun finishArranging() {
        _arranging.value = false
        orderDrafts.value.keys.forEach(::saveOrder)
    }

    /** Arrange mode's drag: [from] takes [to]'s place in [placement]'s list, the cards between shifting up or down one. */
    fun moveCamera(placement: CameraPlacement, from: String, to: String) {
        val current = orderDrafts.value[placement] ?: shownNames(placement) ?: return
        val fromIndex = current.indexOf(from)
        val toIndex = current.indexOf(to)
        if (fromIndex < 0 || toIndex < 0 || fromIndex == toIndex) return
        val moved = current.toMutableList().apply { add(toIndex, removeAt(fromIndex)) }
        orderDrafts.update { it + (placement to moved) }
    }

    /** A drag let go: [placement]'s list is saved in the order it now has. */
    fun saveOrder(placement: CameraPlacement) {
        val order = orderDrafts.value[placement] ?: return
        // The draft stays until the saved order is read back (see savedLayouts).
        viewModelScope.launch { saveCameraOrderUseCase(order) }
    }

    /** A quarter turn of [cameraName]'s picture, saved at once. */
    fun turnCamera(cameraName: String, clockwise: Boolean) {
        saveOrientation(cameraName, arrangement.value.orientation(cameraName).turned(clockwise))
    }

    /** Leaves [cameraName] off the Home page, or puts it back ([hidden] false), saved at once. */
    fun setCameraHidden(cameraName: String, hidden: Boolean) {
        hiddenDrafts.update { it + (cameraName to hidden) }
        // The draft stays until the saved choice is read back (see savedLayouts).
        viewModelScope.launch { setCameraHiddenUseCase(cameraName, hidden) }
    }

    private fun saveOrientation(cameraName: String, orientation: CameraOrientation) {
        orientationDrafts.update { it + (cameraName to orientation) }
        // The draft stays until the saved turn is read back (see savedLayouts).
        viewModelScope.launch { setCameraOrientationUseCase(cameraName, orientation) }
    }

    private fun shownNames(placement: CameraPlacement): List<String>? =
        (if (placement == CameraPlacement.Indoor) indoorCameras.value else cameras.value)?.map { it.camera.name }

    /** The saved layouts, and Arrange mode's changes not saved yet over them. */
    private data class Arrangement(
        val layouts: Map<String, CameraLayout>,
        val orders: Map<CameraPlacement, List<String>>,
        val orientations: Map<String, CameraOrientation>,
        val hiddens: Map<String, Boolean>,
    ) {
        fun arranged(cameras: List<Camera>, placement: CameraPlacement): List<Camera> = arrangedCameras(cameras, layouts, orders[placement])

        fun orientation(cameraName: String): CameraOrientation =
            orientations[cameraName] ?: layouts[cameraName]?.orientation ?: CameraOrientation.UPRIGHT

        fun crop(cameraName: String): CameraCrop = layouts[cameraName]?.crop ?: CameraCrop.WHOLE

        fun hidden(cameraName: String): Boolean = hiddens[cameraName] ?: layouts[cameraName]?.hidden ?: false
    }

    private fun tile(camera: Camera, serverUrl: String?, nestFit: VideoFit, arrangement: Arrangement): CameraTile {
        // A Nest camera Frigate plays has Frigate's live snapshot for a poster, and Frigate's page.
        val nest = camera.source == CameraSource.Nest
        val videoFit = nestFit.takeIf { camera.fromNest }
        val orientation = arrangement.orientation(camera.name)
        val crop = arrangement.crop(camera.name)
        val hidden = arrangement.hidden(camera.name)
        if (serverUrl == null || !camera.enabled) {
            return CameraTile(camera, streamUrl = null, posterUrl = null, videoFit = videoFit, orientation = orientation, crop = crop, hidden = hidden)
        }
        // The grid uses the camera's (possibly lower-quality) grid stream — full quality is
        // reserved for the single-camera detail view.
        return CameraTile(
            camera = camera,
            streamUrl = getLiveStreamUrlUseCase(serverUrl, camera.gridStreamName),
            posterUrl = if (nest) {
                getLiveStillUrlUseCase(serverUrl, camera.gridStreamName)
            } else {
                getCameraSnapshotUrlUseCase(serverUrl, camera.name, height = GRID_POSTER_HEIGHT)
            },
            webRtcSignalingUrl = getLiveWebRtcSignalingUrlUseCase(serverUrl, camera.gridStreamName),
            videoFit = videoFit,
            orientation = orientation,
            crop = crop,
            posterIsLastSeen = nest,
            hidden = hidden,
        )
    }

    private companion object {
        /** Server-side downscale for grid posters: plenty for a card, ~30 KB per refresh instead of a full detect frame. */
        const val GRID_POSTER_HEIGHT = 480

        /** The shortest a pull to refresh holds the band open: one sweep of its scan, as on the Moments tab. */
        const val MIN_REFRESH_MS = 900L

        /** The longest: about one request's timeout, after which the band closes on whatever has landed. */
        const val MAX_REFRESH_MS = 8_000L
    }
}
