package com.meticulouscreations.homesafe.viewmodel

import androidx.compose.runtime.Immutable
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.meticulouscreations.homesafe.domain.model.CameraLinks
import com.meticulouscreations.homesafe.domain.model.MomentCategory
import com.meticulouscreations.homesafe.domain.model.MomentEvent
import com.meticulouscreations.homesafe.domain.model.MomentPresentation
import com.meticulouscreations.homesafe.domain.model.MomentVisit
import com.meticulouscreations.homesafe.domain.model.VisitKind
import com.meticulouscreations.homesafe.domain.model.cameraDisplayName
import com.meticulouscreations.homesafe.domain.model.canMarkNotPerson
import com.meticulouscreations.homesafe.domain.model.downloadFileName
import com.meticulouscreations.homesafe.domain.model.endOfDayEpochSeconds
import com.meticulouscreations.homesafe.domain.model.groupIntoVisits
import com.meticulouscreations.homesafe.domain.model.isGenericCar
import com.meticulouscreations.homesafe.domain.model.isPhantom
import com.meticulouscreations.homesafe.domain.model.present
import com.meticulouscreations.homesafe.domain.usecase.DownloadMomentClipUseCase
import com.meticulouscreations.homesafe.domain.usecase.GetEventThumbnailUrlUseCase
import com.meticulouscreations.homesafe.domain.usecase.GetMomentClipStreamUseCase
import com.meticulouscreations.homesafe.domain.usecase.GetRecordingSnapshotUrlUseCase
import com.meticulouscreations.homesafe.domain.usecase.LoadOlderMomentsUseCase
import com.meticulouscreations.homesafe.domain.usecase.MarkNotAPersonUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObserveCameraLinksUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObserveCamerasUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObserveCurrentServerUrlUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObserveMomentsErrorUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObserveMomentsPagingUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObserveMomentsUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObservePhantomSpotsUseCase
import com.meticulouscreations.homesafe.domain.usecase.RefreshCameraLinksUseCase
import com.meticulouscreations.homesafe.domain.usecase.RefreshMomentsUseCase
import com.meticulouscreations.homesafe.domain.usecase.RefreshPhantomSpotsUseCase
import com.meticulouscreations.homesafe.domain.usecase.ShowMomentsBeforeUseCase
import com.meticulouscreations.homesafe.domain.usecase.ShowMomentsFromCameraUseCase
import com.meticulouscreations.homesafe.domain.usecase.UndoNotAPersonUseCase
import com.meticulouscreations.homesafe.text.UiText
import com.meticulouscreations.homesafe.text.userMessage
import com.meticulouscreations.homesafe.ui.components.PlayerRequest
import com.meticulouscreations.homesafe.ui.components.SeekCommand
import com.meticulouscreations.homesafe.ui.components.VideoSource
import dev.zacsweers.metro.AppScope
import dev.zacsweers.metro.ContributesIntoMap
import dev.zacsweers.metro.Inject
import dev.zacsweers.metrox.viewmodel.ViewModelKey
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.moments_clip_load_failed
import homesafe.shared.generated.resources.moments_clip_play_failed
import homesafe.shared.generated.resources.moments_not_a_person_mark_failed
import homesafe.shared.generated.resources.moments_not_a_person_undo_failed
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.conflate
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.flow.filterNotNull
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.datetime.LocalDate
import kotlinx.datetime.TimeZone
import kotlinx.datetime.toLocalDateTime
import kotlin.time.Clock
import kotlin.time.ExperimentalTime

/**
 * A feed entry plus everything the card needs to draw it. [thumbnailUrl] is null only while disconnected.
 *
 * For one detection that is all there is. For several folded into a visit or a household car's
 * routine stretch ([kind]), [event] is the one a tap plays and whose thumbnail stands for the
 * lot, [presentation] reads for the whole entry, and [clips] lists each stretch of footage in it
 * ([com.meticulouscreations.homesafe.domain.model.MomentTake]), oldest first, for the card to open onto.
 */
@Immutable
data class MomentItem(
    val event: MomentEvent,
    val presentation: MomentPresentation,
    val thumbnailUrl: String?,
    /** What the list keys the entry on: stays put while a visit grows newer clips. */
    val key: String = event.id,
    val kind: VisitKind = VisitKind.SINGLE,
    val clips: List<MomentClip> = emptyList(),
    /** [event] is a car the classifier left unnamed, and nothing else in the entry was named: it can be tagged as a known car. */
    val canTagCar: Boolean = false,
    /** [event] is a person nobody put a name to, and nothing else in the entry was named: it can be marked "Not a person". */
    val canMarkNotPerson: Boolean = false,
    /**
     * The cameras a person's visit was seen on, in the order they walked (Frigate's names), when
     * more than one: the full-screen page offers the others at the same instant. Empty otherwise.
     */
    val cameras: List<String> = emptyList(),
)

/** One take inside a folded entry — its [event] is the clip that plays — as its row in the opened list reads. */
@Immutable
data class MomentClip(
    val event: MomentEvent,
    /** "6:55 PM" */
    val timeLabel: UiText,
    /** "Person on the front lawn" */
    val title: UiText,
    /** "0:12", or null while still in progress. */
    val durationLabel: String?,
    /** A car the classifier left unnamed, which can be tagged as a known car. */
    val canTagCar: Boolean = false,
    /** A person nobody put a name to, which can be marked "Not a person". */
    val canMarkNotPerson: Boolean = false,
    /** "Front Door": which camera the clip is on, when its visit was seen on more than one; null otherwise. */
    val cameraLabel: String? = null,
)

/**
 * A "Not a person" in progress or just done, at most one at a time. [marked] is set once the relay
 * took it, for the feed to offer Undo; [error] once it didn't.
 */
@Immutable
data class NotAPersonUiState(
    val markingEventId: String? = null,
    val marked: MomentEvent? = null,
    /** "Couldn't mark it: …", said in full. */
    val error: UiText? = null,
)

/** A date header and the cards beneath it, in feed order. */
@Immutable
data class MomentGroup(val dateGroup: UiText, val dateSubLabel: UiText, val items: List<MomentItem>)

/** A camera the feed can be narrowed to: Frigate's key for it, and what the UI calls it. */
@Immutable
data class MomentCameraOption(val name: String, val displayName: String)

@Immutable
data class MomentsUiState(
    val groups: List<MomentGroup> = emptyList(),
    val selectedCategory: MomentCategory = MomentCategory.ALL,
    /**
     * Hides what Frigate put a name to — a recognised face, one of the household's cars — so
     * what is left is the people and vehicles nobody here knows. Combines with [selectedCategory].
     */
    val unfamiliarOnly: Boolean = false,
    /** Every camera on the server, in the server's order, for the camera filter. */
    val cameras: List<MomentCameraOption> = emptyList(),
    /** The camera the feed is narrowed to; null shows every camera. */
    val selectedCamera: MomentCameraOption? = null,
    val error: UiText? = null,
    /**
     * The day the feed was opened at, when it was: it shows that day and earlier, newest first.
     * Null is the live feed.
     */
    val historyDay: LocalDate? = null,
    /** The server has older detections below the last loaded; the feed can ask for the next page. */
    val hasOlder: Boolean = false,
    /** The next page down is on its way. */
    val loadingOlder: Boolean = false,
    /** A pull to refresh is asking the server for the newest page. */
    val refreshing: Boolean = false,
    /** The card currently opened to play its clip, if any. */
    val expandedEventId: String? = null,
    /** The clip player request for [expandedEventId]; null while it's being resolved. */
    val clipRequest: PlayerRequest? = null,
    /** A frame from the recording at the event's start: on screen the instant the card opens, before the clip URL is even resolved. */
    val clipPosterUrl: String? = null,
    val clipError: UiText? = null,
    /** True from the moment a clip is requested until the player reports it is no longer buffering. */
    val clipBuffering: Boolean = false,
)

/** The cameras of the entry [eventId] plays in, when it is a person's visit across linked cameras; empty otherwise. */
internal fun MomentsUiState.visitCameras(eventId: String): List<String> =
    groups.firstNotNullOfOrNull { group -> group.items.firstOrNull { item -> item.event.id == eventId || item.clips.any { it.event.id == eventId } } }
        ?.cameras
        .orEmpty()

/** The download state of, at most, one card at a time — a card's icon reads this by matching [eventId]. */
@Immutable
data class DownloadUiState(
    val downloadingEventId: String? = null,
    /** Set once [downloadingEventId]'s attempt finishes; null error means success. Cleared again shortly after. */
    val resultEventId: String? = null,
    /** Why the download failed, often in the server's own words. */
    val resultError: UiText? = null,
)

/**
 * A visit as its card: [thumbnailUrl] stands for it, and a folded one lists its clips, one per take.
 * What the feed and the previews draw from.
 */
internal fun MomentVisit.toItem(day: LocalDate, thumbnailUrl: String?): MomentItem {
    // A person who walked between linked cameras: each clip says which camera it is on.
    val shownCameras = cameras.takeIf { kind == VisitKind.VISIT && it.size > 1 }.orEmpty()
    val clips = if (kind == VisitKind.SINGLE) {
        emptyList()
    } else {
        // One row per take: overlapping detections are the same footage, so listing
        // each would play the same seconds several times over.
        takes.map { take ->
            val event = take.lead
            val p = event.present(day)
            MomentClip(
                event,
                p.timeLabel,
                p.title,
                p.durationLabel,
                canTagCar = event.isGenericCar,
                canMarkNotPerson = event.canMarkNotPerson,
                cameraLabel = event.cameraDisplayName.takeIf { shownCameras.isNotEmpty() },
            )
        }
    }
    // A household car's routine is named by definition; a visit with a name in it reads as that name.
    val canTagCar = kind != VisitKind.ROUTINE && !isFamiliar && lead.isGenericCar
    // Likewise a visit with a known face in it is someone's, whatever else the detector saw.
    val canMarkNotPerson = kind != VisitKind.ROUTINE && !isFamiliar && lead.canMarkNotPerson
    return MomentItem(
        lead,
        present(day),
        thumbnailUrl,
        key = key,
        kind = kind,
        clips = clips,
        canTagCar = canTagCar,
        canMarkNotPerson = canMarkNotPerson,
        cameras = shownCameras,
    )
}

/**
 * The feed as a poll found it, with what its cards' times and days are read against: [day]
 * ("Today", "Yesterday") and the phone's [zone]. A new day or zone is a new feed to present, even
 * when no moment has changed.
 */
private data class DatedFeed(val events: List<MomentEvent>, val day: LocalDate, val zone: TimeZone, val links: CameraLinks)

@OptIn(ExperimentalTime::class)
@Inject
@ViewModelKey
@ContributesIntoMap(AppScope::class)
class MomentsViewModel(
    observeMomentsUseCase: ObserveMomentsUseCase,
    observeMomentsErrorUseCase: ObserveMomentsErrorUseCase,
    observeMomentsPagingUseCase: ObserveMomentsPagingUseCase,
    observeCurrentServerUrlUseCase: ObserveCurrentServerUrlUseCase,
    observeCamerasUseCase: ObserveCamerasUseCase,
    private val loadOlderMomentsUseCase: LoadOlderMomentsUseCase,
    private val showMomentsBeforeUseCase: ShowMomentsBeforeUseCase,
    private val showMomentsFromCameraUseCase: ShowMomentsFromCameraUseCase,
    private val refreshMomentsUseCase: RefreshMomentsUseCase,
    private val getMomentClipStreamUseCase: GetMomentClipStreamUseCase,
    private val downloadMomentClipUseCase: DownloadMomentClipUseCase,
    private val getEventThumbnailUrlUseCase: GetEventThumbnailUrlUseCase,
    private val getRecordingSnapshotUrlUseCase: GetRecordingSnapshotUrlUseCase,
    observePhantomSpotsUseCase: ObservePhantomSpotsUseCase,
    private val refreshPhantomSpotsUseCase: RefreshPhantomSpotsUseCase,
    observeCameraLinksUseCase: ObserveCameraLinksUseCase,
    private val refreshCameraLinksUseCase: RefreshCameraLinksUseCase,
    private val markNotAPersonUseCase: MarkNotAPersonUseCase,
    private val undoNotAPersonUseCase: UndoNotAPersonUseCase,
    private val clock: Clock,
    /**
     * Where the feed is folded into visits, presented and grouped by day, off the main thread:
     * a hundred moments and more, again whenever they or the filters change. A test hands in its own.
     */
    private val feedDispatcher: CoroutineDispatcher = Dispatchers.Default,
) : ViewModel() {

    private val serverUrl: StateFlow<String?> = observeCurrentServerUrlUseCase()

    private val _selectedCategory = MutableStateFlow(MomentCategory.ALL)
    private val _unfamiliarOnly = MutableStateFlow(false)
    private val _selectedCameraName = MutableStateFlow<String?>(null)
    private val _historyDay = MutableStateFlow<LocalDate?>(null)
    private val _refreshing = MutableStateFlow(false)
    private val _clip = MutableStateFlow(ClipState())
    private var clipJob: Job? = null
    private var clipSeekSequence = 0L

    private val _downloadState = MutableStateFlow(DownloadUiState())
    val downloadState: StateFlow<DownloadUiState> = _downloadState.asStateFlow()
    private var downloadJob: Job? = null

    private val _notAPersonState = MutableStateFlow(NotAPersonUiState())
    val notAPersonState: StateFlow<NotAPersonUiState> = _notAPersonState.asStateFlow()

    /**
     * The feed without its phantom people (see [com.meticulouscreations.homesafe.domain.model.PhantomSpot]):
     * what the relay no longer pushes, the feed no longer shows, so one "Not a person" on a card
     * clears every re-detection of the same thing at the same spot.
     */
    private val visibleEvents: Flow<DatedFeed> =
        combine(observeMomentsUseCase(), observePhantomSpotsUseCase(), observeCameraLinksUseCase()) { events, spots, links ->
            DatedFeed(events.filterNot { it.isPhantom(spots) }, today(), TimeZone.currentSystemDefault(), links)
        }
            // The repository hands the feed back after every poll, changed or not. Only a change
            // (or midnight, or a new time zone, which move the days and times) is worth folding
            // and grouping again.
            .distinctUntilChanged()

    /**
     * What the feed is narrowed to. A picked camera the server no longer lists (a switch to
     * another server, a camera removed from the config) reads as every camera, rather than a
     * filter nobody can see the option for; while the list is still loading it is kept.
     */
    private val filters: StateFlow<Filters> = combine(
        _selectedCategory,
        _unfamiliarOnly,
        _selectedCameraName,
        observeCamerasUseCase(),
    ) { category, unfamiliarOnly, cameraName, cameras ->
        val options = cameras.map { MomentCameraOption(it.name, it.displayName) }
        val camera = cameraName?.let { name ->
            options.firstOrNull { it.name == name } ?: MomentCameraOption(name, cameraDisplayName(name)).takeIf { options.isEmpty() }
        }
        Filters(category, unfamiliarOnly, options, camera)
    }.stateIn(viewModelScope, SharingStarted.Eagerly, Filters(MomentCategory.ALL, false, emptyList(), null))

    init {
        // The repository outlives this view model, and with it the day a previous feed was opened
        // at: an app closed on "Sep 25" and reopened in the same process would otherwise show that
        // day's moments — and stop polling, since a day in the past doesn't change — under a
        // calendar chip that says the feed is live. This one starts live, so the repository does too.
        showMomentsBeforeUseCase(null)
        // The server does the narrowing (a quiet camera's moments would otherwise be pages deep
        // beneath a busy one's), so the repository follows the camera in force for as long as
        // this view model lives — including when a vanished camera falls back to every camera,
        // and on creation, where it undoes a narrowing a previous feed left behind.
        viewModelScope.launch {
            filters.map { it.camera?.name }.distinctUntilChanged().collect { showMomentsFromCameraUseCase(it) }
        }
        // A new camera is a new feed: the open clip's card is about to vanish with the old one.
        viewModelScope.launch {
            filters.map { it.camera?.name }.distinctUntilChanged().drop(1).collect { collapse() }
        }
        // The relay's phantom spots and linked cameras, again for each server (and each route to it) the feed is shown for.
        viewModelScope.launch {
            serverUrl.filterNotNull().distinctUntilChanged().collect {
                refreshPhantomSpotsUseCase()
                refreshCameraLinksUseCase()
            }
        }
    }

    /**
     * The cards: the feed filtered, folded into visits, presented and grouped by day. Everything
     * that isn't about the open clip.
     */
    private val feed: Flow<MomentsUiState> = combine(
        visibleEvents,
        filters,
        observeMomentsErrorUseCase(),
        observeMomentsPagingUseCase(),
        serverUrl,
    ) { polled, filters, error, paging, serverUrl ->
        // Asked again rather than taken from the poll: a past day's feed stops polling once it
        // has been fetched, and a filter changed after midnight should still group by the new day.
        val day = today()
        val category = filters.category
        val cameraName = filters.camera?.name
        val items = polled.events
            .filter { category == MomentCategory.ALL || it.category == category }
            // The server already narrowed the feed; this only hides the old camera's cards in the
            // moment between a pick and the repository starting over.
            .filter { cameraName == null || it.cameraName == cameraName }
            // Folded after the filters, so a visit's gaps are judged between the detections on
            // screen, and before "unfamiliar only", which judges the visit as a whole. Narrowed to
            // one camera, a visit across linked cameras shows that camera's part.
            .groupIntoVisits(polled.links)
            .filter { !filters.unfamiliarOnly || !it.isFamiliar }
            .map { visit ->
                val lead = visit.lead
                // Built here, not in the card, so a LAN/Tailscale route flip re-points every thumbnail at once.
                // Deliberately NOT gated on hasSnapshot: that flag is about the full-frame snapshot.jpg, which
                // needs `snapshots: enabled` in Frigate's config. The object thumbnail is served for every
                // tracked object regardless (verified: has_snapshot=false yet thumbnail.jpg -> 200), so
                // gating on it would hide thumbnails for every real detection on a server without snapshots.
                val thumb = serverUrl?.let { getEventThumbnailUrlUseCase(it, lead.id) }
                visit.toItem(day, thumb)
            }
        // groupBy preserves encounter order, and the feed arrives newest-first, so "Today" leads.
        val groups = items
            .groupBy { it.presentation.dateGroup to it.presentation.dateSubLabel }
            .map { (key, group) -> MomentGroup(key.first, key.second, group) }
        MomentsUiState(
            groups = groups,
            selectedCategory = category,
            unfamiliarOnly = filters.unfamiliarOnly,
            cameras = filters.cameras,
            selectedCamera = filters.camera,
            error = error,
            hasOlder = paging.hasOlder,
            loadingOlder = paging.loadingOlder,
        )
    }.flowOn(feedDispatcher).conflate()

    val uiState: StateFlow<MomentsUiState> = combine(feed, _historyDay, _refreshing, _clip) { feed, historyDay, refreshing, clip ->
        feed.copy(
            historyDay = historyDay,
            refreshing = refreshing,
            expandedEventId = clip.eventId,
            clipRequest = clip.request,
            clipPosterUrl = clip.posterUrl,
            clipError = clip.error,
            clipBuffering = clip.buffering,
        )
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), MomentsUiState())

    fun selectCategory(category: MomentCategory) {
        _selectedCategory.value = category
    }

    /** Shows only what Frigate couldn't put a name to (see [MomentsUiState.unfamiliarOnly]), or everything again. */
    fun setUnfamiliarOnly(unfamiliarOnly: Boolean) {
        _unfamiliarOnly.value = unfamiliarOnly
    }

    /** Narrows the feed to one camera, by its Frigate name (the server is asked for just its moments); null shows every camera again. */
    fun selectCamera(cameraName: String?) {
        _selectedCameraName.value = cameraName
    }

    /**
     * Opens the feed at the end of [day] — that day and earlier, newest first — or, with null,
     * back at now. The open clip closes with the feed it was in: the card it belonged to is
     * about to vanish, and a player under a list that just changed underneath it is a confusing thing.
     */
    fun showDay(day: LocalDate?) {
        if (_historyDay.value == day) return
        collapse()
        _historyDay.value = day
        showMomentsBeforeUseCase(day?.endOfDayEpochSeconds(TimeZone.currentSystemDefault()))
    }

    /**
     * Pull to refresh: asks the server for the newest page now. The indicator stays up for at
     * least [MIN_REFRESH_MS] — one sweep of its scan — so a fast answer reads as one rather than
     * a flicker. A pull while one is running is the same refresh.
     */
    fun refresh() {
        if (!_refreshing.compareAndSet(expect = false, update = true)) return
        viewModelScope.launch {
            try {
                coroutineScope {
                    launch { delay(MIN_REFRESH_MS) }
                    launch { refreshPhantomSpotsUseCase() }
                    launch { refreshCameraLinksUseCase() }
                    refreshMomentsUseCase()
                }
            } finally {
                _refreshing.value = false
            }
        }
    }

    /** Asks for the next page down. Safe to call freely: the repository ignores it while one is in flight or nothing is left. */
    fun loadOlder() {
        viewModelScope.launch { loadOlderMomentsUseCase() }
    }

    /** Tapping the open card closes it; tapping another swaps to it. Only events with a clip open. */
    fun toggleExpanded(event: MomentEvent) {
        if (_clip.value.eventId == event.id || !event.hasClip) {
            collapse()
            return
        }
        clipJob?.cancel()
        // The poster is known from the event alone, so it goes up before the clip URL is resolved
        // and stays as the player's own poster until the clip's first frame paints over it.
        val posterUrl = serverUrl.value?.let {
            getRecordingSnapshotUrlUseCase(it, event.cameraName, event.startEpochSeconds, height = CLIP_POSTER_HEIGHT)
        }
        _clip.value = ClipState(eventId = event.id, posterUrl = posterUrl)
        clipJob = viewModelScope.launch {
            runCatching { getMomentClipStreamUseCase(event.id) }
                .onSuccess { stream ->
                    _clip.update {
                        if (it.eventId != event.id) {
                            it
                        } // buffering=true up front: the player shows only its poster until the first
                        // frame, so the UI must assume loading until it hears otherwise.
                        else {
                            it.copy(
                                request = PlayerRequest(VideoSource.Recording(stream.url, stream.headers, startPositionMs = 0, posterUrl = posterUrl)),
                                buffering = true,
                            )
                        }
                    }
                }
                .onFailure { e ->
                    _clip.update { if (it.eventId != event.id) it else it.copy(error = e.userMessage(Res.string.moments_clip_load_failed)) }
                }
        }
    }

    fun collapse() {
        clipJob?.cancel()
        _clip.value = ClipState()
    }

    fun onClipBuffering(isBuffering: Boolean) {
        _clip.update { if (it.request != null) it.copy(buffering = isBuffering) else it }
    }

    /**
     * The open clip played to its end. In a visit, the next of its takes with a clip opens and
     * plays, so a visit plays straight through, from the yard's camera on to the door's; a household car's routine doesn't (its sightings
     * are hours apart, not one visit). Otherwise the clip stays on its last frame, paused, for a
     * tap ([toggleClipPaused]) to play it again from the start.
     */
    fun onClipEnded() {
        val clip = _clip.value
        val eventId = clip.eventId ?: return
        if (clip.request == null) return
        val entry = uiState.value.groups.firstNotNullOfOrNull { group ->
            group.items.firstOrNull { item -> item.event.id == eventId || item.clips.any { it.event.id == eventId } }
        }
        val next = entry?.takeIf { it.kind == VisitKind.VISIT }?.clips?.let { clips ->
            val index = clips.indexOfFirst { it.event.id == eventId }
            if (index < 0) null else clips.drop(index + 1).firstOrNull { it.event.hasClip }?.event
        }
        if (next != null) {
            toggleExpanded(next)
        } else {
            _clip.update { if (it.eventId == eventId) it.copy(ended = true, request = it.request?.copy(playWhenReady = false)) else it }
        }
    }

    /** A tap on the open clip: pauses it, plays it on, or — once it has ended — plays it again from the start. */
    fun toggleClipPaused() {
        val seekId = ++clipSeekSequence
        _clip.update { clip ->
            val request = clip.request
            when {
                request == null -> clip
                clip.ended -> clip.copy(ended = false, request = request.copy(seek = SeekCommand(id = seekId, positionMs = 0), playWhenReady = true))
                else -> clip.copy(request = request.copy(playWhenReady = !request.playWhenReady))
            }
        }
    }

    /** The player gave up on the clip (bad status, expired session, purged event): say so instead of a blank box. */
    fun onClipPlaybackError() {
        _clip.update { if (it.eventId != null) it.copy(error = UiText.of(Res.string.moments_clip_play_failed), buffering = false) else it }
    }

    /** Downloads one event's clip at a time; a tap on another card's download button cancels an in-flight one. */
    fun downloadClip(event: MomentEvent) {
        if (!event.hasClip || _downloadState.value.downloadingEventId == event.id) return
        downloadJob?.cancel()
        _downloadState.value = DownloadUiState(downloadingEventId = event.id)
        downloadJob = viewModelScope.launch {
            val result = downloadMomentClipUseCase(event.id, event.downloadFileName())
            _downloadState.value = DownloadUiState(resultEventId = event.id, resultError = result.exceptionOrNull()?.userMessage())
            delay(RESULT_FLASH_MS)
            // Only clear if nothing newer has started/finished in the meantime.
            _downloadState.update { if (it.resultEventId == event.id) DownloadUiState() else it }
        }
    }

    /**
     * Marks [event] "Not a person" (see [MarkNotAPersonUseCase]). Once the relay has it, the card
     * and every re-detection at the same spot leave the feed, and [notAPersonState] offers Undo.
     * One at a time, and never cancelled: a mark the relay kept but the app stopped listening for
     * would be a spot nobody could see to undo. A tap while one is on its way is let go.
     */
    fun markNotAPerson(event: MomentEvent) {
        if (!event.canMarkNotPerson || _notAPersonState.value.markingEventId != null) return
        _notAPersonState.value = NotAPersonUiState(markingEventId = event.id)
        viewModelScope.launch {
            markNotAPersonUseCase(event.id)
                .onSuccess {
                    if (_clip.value.eventId == event.id) collapse()
                    flashNotAPerson(NotAPersonUiState(marked = event))
                }
                .onFailure { flashNotAPerson(NotAPersonUiState(error = it.userMessage(Res.string.moments_not_a_person_mark_failed))) }
        }
    }

    /** Takes the last "Not a person" back: its card, and the re-detections it hid, return. */
    fun undoNotAPerson() {
        val event = _notAPersonState.value.marked ?: return
        _notAPersonState.value = NotAPersonUiState()
        viewModelScope.launch {
            undoNotAPersonUseCase(event.id).onFailure { flashNotAPerson(NotAPersonUiState(error = it.userMessage(Res.string.moments_not_a_person_undo_failed))) }
        }
    }

    /** Shows [state] (the Undo offer, or why not) for [NOT_A_PERSON_FLASH_MS], unless something newer replaces it first. */
    private fun flashNotAPerson(state: NotAPersonUiState) {
        _notAPersonState.value = state
        viewModelScope.launch {
            delay(NOT_A_PERSON_FLASH_MS)
            _notAPersonState.update { if (it === state) NotAPersonUiState() else it }
        }
    }

    /** The Undo offer (or the error) has been seen and let go. */
    fun dismissNotAPerson() {
        _notAPersonState.update { if (it.markingEventId != null) it else NotAPersonUiState() }
    }

    private fun today(): LocalDate = clock.now().toLocalDateTime(TimeZone.currentSystemDefault()).date

    private data class Filters(val category: MomentCategory, val unfamiliarOnly: Boolean, val cameras: List<MomentCameraOption>, val camera: MomentCameraOption?)

    private data class ClipState(
        val eventId: String? = null,
        val request: PlayerRequest? = null,
        val posterUrl: String? = null,
        val error: UiText? = null,
        val buffering: Boolean = false,
        /** The clip played to its end and stopped there (see [onClipEnded]). */
        val ended: Boolean = false,
    )

    private companion object {
        const val RESULT_FLASH_MS = 2_500L

        /** How long a "Not a person" offers Undo (or says why it failed) before it lets itself go. */
        const val NOT_A_PERSON_FLASH_MS = 8_000L

        /** The shortest a pull to refresh shows its scan for, however quickly the server answers. */
        const val MIN_REFRESH_MS = 900L

        /** The clip box is full-width 16:9; a 480-tall frame is sharp enough and ~30 KB. */
        const val CLIP_POSTER_HEIGHT = 480
    }
}
