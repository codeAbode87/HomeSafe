package com.meticulouscreations.homesafe.ui.screens

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.scrollBy
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.wrapContentWidth
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowDropDown
import androidx.compose.material.icons.filled.CalendarMonth
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.DirectionsCar
import androidx.compose.material.icons.filled.Download
import androidx.compose.material.icons.filled.ErrorOutline
import androidx.compose.material.icons.filled.ExpandLess
import androidx.compose.material.icons.filled.ExpandMore
import androidx.compose.material.icons.filled.Fullscreen
import androidx.compose.material.icons.filled.GraphicEq
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.PersonOff
import androidx.compose.material.icons.filled.PersonSearch
import androidx.compose.material.icons.filled.Pets
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Sell
import androidx.compose.material.icons.filled.Videocam
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularWavyProgressIndicator
import androidx.compose.material3.ContainedLoadingIndicator
import androidx.compose.material3.DatePicker
import androidx.compose.material3.DatePickerDialog
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ExperimentalMaterial3ExpressiveApi
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.FilledTonalIconButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.LoadingIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SelectableDates
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberDatePickerState
import androidx.compose.material3.ripple
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import coil3.compose.AsyncImage
import coil3.compose.LocalPlatformContext
import com.meticulouscreations.homesafe.domain.model.MomentCategory
import com.meticulouscreations.homesafe.domain.model.MomentEvent
import com.meticulouscreations.homesafe.domain.model.VisitKind
import com.meticulouscreations.homesafe.domain.model.shortLabel
import com.meticulouscreations.homesafe.domain.model.whenAndWhere
import com.meticulouscreations.homesafe.text.UiText
import com.meticulouscreations.homesafe.text.resolve
import com.meticulouscreations.homesafe.ui.components.ApertureRefreshBox
import com.meticulouscreations.homesafe.ui.components.CameraStreamPlayer
import com.meticulouscreations.homesafe.ui.components.PlayerRequest
import com.meticulouscreations.homesafe.ui.components.PulsingDot
import com.meticulouscreations.homesafe.ui.components.eventThumbnailRequest
import com.meticulouscreations.homesafe.ui.fitVideo
import com.meticulouscreations.homesafe.ui.theme.LocalFrigateExtraColors
import com.meticulouscreations.homesafe.ui.theme.segmentedCardShape
import com.meticulouscreations.homesafe.ui.windowHeight
import com.meticulouscreations.homesafe.viewmodel.DownloadUiState
import com.meticulouscreations.homesafe.viewmodel.MomentCameraOption
import com.meticulouscreations.homesafe.viewmodel.MomentCarTagViewModel
import com.meticulouscreations.homesafe.viewmodel.MomentGroup
import com.meticulouscreations.homesafe.viewmodel.MomentItem
import com.meticulouscreations.homesafe.viewmodel.MomentsUiState
import com.meticulouscreations.homesafe.viewmodel.MomentsViewModel
import com.meticulouscreations.homesafe.viewmodel.NotAPersonUiState
import com.meticulouscreations.homesafe.viewmodel.visitCameras
import dev.zacsweers.metrox.viewmodel.metroViewModel
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.common_cancel
import homesafe.shared.generated.resources.moments_category_all
import homesafe.shared.generated.resources.moments_category_animals
import homesafe.shared.generated.resources.moments_category_people
import homesafe.shared.generated.resources.moments_category_vehicles
import homesafe.shared.generated.resources.moments_clip_pause
import homesafe.shared.generated.resources.moments_clip_resume
import homesafe.shared.generated.resources.moments_close_clip
import homesafe.shared.generated.resources.moments_download_clip
import homesafe.shared.generated.resources.moments_download_failed
import homesafe.shared.generated.resources.moments_downloaded
import homesafe.shared.generated.resources.moments_empty_camera
import homesafe.shared.generated.resources.moments_empty_error
import homesafe.shared.generated.resources.moments_empty_filtered
import homesafe.shared.generated.resources.moments_empty_filtered_on_camera
import homesafe.shared.generated.resources.moments_empty_history
import homesafe.shared.generated.resources.moments_empty_history_more
import homesafe.shared.generated.resources.moments_empty_history_more_on_camera
import homesafe.shared.generated.resources.moments_empty_history_on_camera
import homesafe.shared.generated.resources.moments_empty_kind_animals
import homesafe.shared.generated.resources.moments_empty_kind_detections
import homesafe.shared.generated.resources.moments_empty_kind_people
import homesafe.shared.generated.resources.moments_empty_kind_unfamiliar_animals
import homesafe.shared.generated.resources.moments_empty_kind_unfamiliar_detections
import homesafe.shared.generated.resources.moments_empty_kind_unfamiliar_people
import homesafe.shared.generated.resources.moments_empty_kind_unfamiliar_vehicles
import homesafe.shared.generated.resources.moments_empty_kind_vehicles
import homesafe.shared.generated.resources.moments_empty_look_further
import homesafe.shared.generated.resources.moments_empty_nothing
import homesafe.shared.generated.resources.moments_feed_end
import homesafe.shared.generated.resources.moments_feed_load_older
import homesafe.shared.generated.resources.moments_filter_all_cameras
import homesafe.shared.generated.resources.moments_filter_by_camera
import homesafe.shared.generated.resources.moments_filter_by_type
import homesafe.shared.generated.resources.moments_filter_selected
import homesafe.shared.generated.resources.moments_filter_unfamiliar
import homesafe.shared.generated.resources.moments_filter_unfamiliar_animals
import homesafe.shared.generated.resources.moments_filter_unfamiliar_only
import homesafe.shared.generated.resources.moments_filter_unfamiliar_people
import homesafe.shared.generated.resources.moments_filter_unfamiliar_vehicles
import homesafe.shared.generated.resources.moments_hide_clips
import homesafe.shared.generated.resources.moments_hide_sightings
import homesafe.shared.generated.resources.moments_history_back_to_latest
import homesafe.shared.generated.resources.moments_history_from
import homesafe.shared.generated.resources.moments_history_pick_day
import homesafe.shared.generated.resources.moments_history_show
import homesafe.shared.generated.resources.moments_live_badge
import homesafe.shared.generated.resources.moments_not_a_person
import homesafe.shared.generated.resources.moments_play_clip
import homesafe.shared.generated.resources.moments_play_full_screen
import homesafe.shared.generated.resources.moments_refresh_action
import homesafe.shared.generated.resources.moments_show_clips
import homesafe.shared.generated.resources.moments_show_sightings
import homesafe.shared.generated.resources.moments_tag_this_car
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.datetime.LocalDate
import kotlinx.datetime.TimeZone
import kotlinx.datetime.atStartOfDayIn
import kotlinx.datetime.toLocalDateTime
import org.jetbrains.compose.resources.StringResource
import org.jetbrains.compose.resources.stringResource
import kotlin.time.Clock
import kotlin.time.ExperimentalTime
import kotlin.time.Instant

/** How many of the list's last items may be on screen before the next page is asked for. */
private const val LOAD_OLDER_LOOKAHEAD = 4

/** How long after an entry opens it is followed as it grows (see [KeepGrowingEntryInView]): the length of the unfold, with room to spare. */
private const val REVEAL_WINDOW_MS = 700L

/**
 * The moment card's preview frame. Narrow enough that a card's title and its time and place
 * still fit beside it on a phone, and tall enough — it fills the card — that the
 * frame reads as a scene rather than a letterboxed strip.
 */
private val THUMBNAIL_WIDTH = 128.dp
private val THUMBNAIL_MIN_HEIGHT = 120.dp

/** A folded entry's clip row: a touch target's height, which is what the tag button in some of them needs. */
private val CLIP_ROW_MIN_HEIGHT = 48.dp

private val MomentCategory.label: StringResource
    get() = when (this) {
        MomentCategory.ALL -> Res.string.moments_category_all
        MomentCategory.PEOPLE -> Res.string.moments_category_people
        MomentCategory.VEHICLES -> Res.string.moments_category_vehicles
        MomentCategory.ANIMALS -> Res.string.moments_category_animals
    }

/** The category chip's label once "Unfamiliar only" is on: "Unfamiliar people", or just "Unfamiliar" for every kind. */
private val MomentCategory.unfamiliarLabel: StringResource
    get() = when (this) {
        MomentCategory.ALL -> Res.string.moments_filter_unfamiliar
        MomentCategory.PEOPLE -> Res.string.moments_filter_unfamiliar_people
        MomentCategory.VEHICLES -> Res.string.moments_filter_unfamiliar_vehicles
        MomentCategory.ANIMALS -> Res.string.moments_filter_unfamiliar_animals
    }

/** What an empty feed says it has none of: "detections", "unfamiliar people". */
private fun MomentCategory.emptyKind(unfamiliarOnly: Boolean): StringResource = when (this) {
    MomentCategory.ALL -> if (unfamiliarOnly) Res.string.moments_empty_kind_unfamiliar_detections else Res.string.moments_empty_kind_detections
    MomentCategory.PEOPLE -> if (unfamiliarOnly) Res.string.moments_empty_kind_unfamiliar_people else Res.string.moments_empty_kind_people
    MomentCategory.VEHICLES -> if (unfamiliarOnly) Res.string.moments_empty_kind_unfamiliar_vehicles else Res.string.moments_empty_kind_vehicles
    MomentCategory.ANIMALS -> if (unfamiliarOnly) Res.string.moments_empty_kind_unfamiliar_animals else Res.string.moments_empty_kind_animals
}

private val MomentCategory.icon: ImageVector?
    get() = when (this) {
        MomentCategory.ALL -> null
        MomentCategory.PEOPLE -> Icons.Filled.Person
        MomentCategory.VEHICLES -> Icons.Filled.DirectionsCar
        MomentCategory.ANIMALS -> Icons.Filled.Pets
    }

/**
 * The "Moments" tab: Frigate's detections, newest first, filterable, each expandable to play its clip.
 *
 * The feed pages: it opens at now (or at the end of a day picked from the calendar chip) and
 * fetches the next page down as the list nears its end, so every day Frigate still holds is
 * reachable by scrolling — and an old one directly, without scrolling through everything since.
 * The top re-reads itself every half minute; pulling the list down asks for it now (see
 * [ApertureRefreshBox]).
 *
 * [onOpenFullScreen] hands a detection off to its camera's detail screen, which plays the
 * recording from that instant on the full-width player — the way out of the card-sized one —
 * with the other cameras of a person's visit across linked cameras (see [MomentItem.cameras]).
 */
@Composable
fun MomentsTabContent(onOpenFullScreen: (MomentEvent, List<String>) -> Unit, modifier: Modifier = Modifier, scrollToTopRequests: ScrollToTopRequests = ScrollToTopRequests.NONE) {
    val viewModel: MomentsViewModel = metroViewModel()
    val state by viewModel.uiState.collectAsStateWithLifecycle()
    val downloadState by viewModel.downloadState.collectAsStateWithLifecycle()
    val notAPersonState by viewModel.notAPersonState.collectAsStateWithLifecycle()
    val tagViewModel: MomentCarTagViewModel = metroViewModel()
    val tagState by tagViewModel.uiState.collectAsStateWithLifecycle()

    TagCarDialog(
        state = tagState,
        onTag = tagViewModel::tag,
        onNewCarDraftChange = tagViewModel::setNewCarDraft,
        onTagAsNewCar = tagViewModel::tagAsNewCar,
        onRetry = tagViewModel::retry,
        onDismiss = tagViewModel::dismiss,
    )
    MomentsFeed(
        state = state,
        downloadState = downloadState,
        onSelectCategory = viewModel::selectCategory,
        onUnfamiliarOnlyChange = viewModel::setUnfamiliarOnly,
        onSelectCamera = viewModel::selectCamera,
        onShowDay = viewModel::showDay,
        onLoadOlder = viewModel::loadOlder,
        onRefresh = viewModel::refresh,
        onCardClick = viewModel::toggleExpanded,
        onClipBuffering = viewModel::onClipBuffering,
        onClipError = viewModel::onClipPlaybackError,
        onDownloadClick = viewModel::downloadClip,
        onFullScreenClick = { event ->
            // Close the inline player on the way out: playback moves to the
            // detail screen, and two players on one clip would both hold audio.
            viewModel.collapse()
            onOpenFullScreen(event, state.visitCameras(event.id))
        },
        modifier = modifier,
        onTagCar = tagViewModel::open,
        notAPersonState = notAPersonState,
        onNotAPerson = viewModel::markNotAPerson,
        onUndoNotAPerson = viewModel::undoNotAPerson,
        onDismissNotAPerson = viewModel::dismissNotAPerson,
        scrollToTopRequests = scrollToTopRequests,
        onClipEnd = viewModel::onClipEnded,
        onClipPauseToggle = viewModel::toggleClipPaused,
    )
}

/**
 * The tab with its state hoisted: what [MomentsTabContent] draws once it has read the view
 * model. Nothing here reaches for a graph, so it can be previewed and tested from fixtures.
 * The only state it keeps is whether the day picker or a filter's menu is up, and which folded
 * entries have their clips listed — facts about this composition, not about the feed.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun MomentsFeed(
    state: MomentsUiState,
    downloadState: DownloadUiState,
    onSelectCategory: (MomentCategory) -> Unit,
    onUnfamiliarOnlyChange: (Boolean) -> Unit,
    onSelectCamera: (String?) -> Unit,
    onShowDay: (LocalDate?) -> Unit,
    onLoadOlder: () -> Unit,
    onCardClick: (MomentEvent) -> Unit,
    onClipBuffering: (Boolean) -> Unit,
    onClipError: () -> Unit,
    onDownloadClick: (MomentEvent) -> Unit,
    onFullScreenClick: (MomentEvent) -> Unit,
    modifier: Modifier = Modifier,
    onRefresh: () -> Unit = {},
    onTagCar: (MomentEvent) -> Unit = {},
    notAPersonState: NotAPersonUiState = NotAPersonUiState(),
    onNotAPerson: (MomentEvent) -> Unit = {},
    onUndoNotAPerson: () -> Unit = {},
    onDismissNotAPerson: () -> Unit = {},
    scrollToTopRequests: ScrollToTopRequests = ScrollToTopRequests.NONE,
    onClipEnd: () -> Unit = {},
    onClipPauseToggle: () -> Unit = {},
) {
    var pickingDay by remember { mutableStateOf(false) }
    // Keyed by MomentItem.key, which holds while a visit grows newer clips.
    var openEntries by remember { mutableStateOf(emptySet<String>()) }
    var justOpenedEntry by remember { mutableStateOf<String?>(null) }

    if (pickingDay) {
        MomentDayPicker(
            initialDayUtcMillis = state.historyDay?.atStartOfDayIn(TimeZone.UTC)?.toEpochMilliseconds(),
            onPick = { day ->
                pickingDay = false
                onShowDay(day)
            },
            onDismiss = { pickingDay = false },
        )
    }

    // The gutters are each row's own (and the list's content padding) rather than the column's,
    // so the list takes drags across the whole window: on a phone on its side the thumbs rest
    // at the edges, out in the gutters.
    val gutter = contentGutter()
    Column(
        modifier = modifier
            .fillMaxSize()
            // Under the shell's floating top bar (see shellTopBarClearance); the filter chips
            // stay put beneath it while the list scrolls under both.
            .padding(top = shellTopBarClearance() + 8.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        // One chip per filter, each opening a menu of its options, rather than a chip per option:
        // a row of category chips already overran a phone's width, and a chip for every camera
        // on top of them would bury most of the choices behind a sideways scroll. The chips wrap
        // rather than scroll: with a camera, a type and a day all picked they don't fit one line
        // on a phone, and a filter in force that has scrolled out of sight reads as no filter.
        FlowRow(
            modifier = Modifier.fillMaxWidth().padding(horizontal = gutter),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
            itemVerticalAlignment = Alignment.CenterVertically,
        ) {
            CameraFilterChip(
                cameras = state.cameras,
                selectedCameraName = state.selectedCamera?.name,
                selectedCameraLabel = state.selectedCamera?.displayName,
                onSelect = onSelectCamera,
            )
            CategoryFilterChip(
                selected = state.selectedCategory,
                unfamiliarOnly = state.unfamiliarOnly,
                onSelect = onSelectCategory,
                onUnfamiliarOnlyChange = onUnfamiliarOnlyChange,
            )
            HistoryChip(
                dayLabel = state.historyDay?.shortLabel()?.resolve(),
                onClick = { pickingDay = true },
                onClear = { onShowDay(null) },
            )
        }

        state.error?.let { message ->
            Text(
                text = message.resolve(),
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.error,
                modifier = Modifier.padding(start = gutter + 16.dp, end = gutter),
            )
        }

        NotAPersonBar(state = notAPersonState, onUndo = onUndoNotAPerson, onDismiss = onDismissNotAPerson, modifier = Modifier.padding(horizontal = gutter))

        // The pull is only for the feed: the filter chips above stay where they are.
        ApertureRefreshBox(isRefreshing = state.refreshing, onRefresh = onRefresh, modifier = Modifier.weight(1f)) {
            if (state.groups.isEmpty()) {
                // A list of one screen-filling item rather than the message alone: the pull needs
                // something to drag, and an empty feed is exactly when someone reaches for it.
                LazyColumn(modifier = Modifier.fillMaxSize(), contentPadding = PaddingValues(horizontal = gutter)) {
                    item(key = "empty", contentType = "empty") {
                        EmptyMoments(
                            category = state.selectedCategory,
                            unfamiliarOnly = state.unfamiliarOnly,
                            cameraLabel = state.selectedCamera?.displayName,
                            historyDayLabel = state.historyDay?.shortLabel()?.resolve(),
                            hasError = state.error != null,
                            hasOlder = state.hasOlder,
                            loadingOlder = state.loadingOlder,
                            onLoadOlder = onLoadOlder,
                            modifier = Modifier.fillParentMaxSize(),
                        )
                    }
                }
            } else {
                val listState = rememberLazyListState()
                LoadOlderWhenNearTheEnd(listState, hasOlder = state.hasOlder, loadingOlder = state.loadingOlder, onLoadOlder = onLoadOlder)
                // Whichever entry just grew — a clip opened, or a visit's clips listed — is scrolled
                // up out from under the floating nav, rather than growing where nobody can see it.
                val playingEntry = state.expandedEventId?.let { id -> state.groups.firstNotNullOfOrNull { g -> g.items.firstOrNull { it.plays(id) }?.key } }
                KeepGrowingEntryInView(listState, trigger = state.expandedEventId, entryKey = playingEntry)
                KeepGrowingEntryInView(listState, trigger = justOpenedEntry, entryKey = justOpenedEntry)
                StayAtTheTopForNewerMoments(listState, topKey = state.groups.first().headerKey)
                LaunchedEffect(listState, scrollToTopRequests) { scrollToTopRequests.collect { listState.animateScrollToItem(0) } }
                LazyColumn(
                    state = listState,
                    modifier = Modifier.fillMaxSize(),
                    contentPadding = PaddingValues(start = gutter, end = gutter, bottom = bottomNavClearance()),
                    verticalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    state.groups.forEachIndexed { groupIndex, group ->
                        item(key = group.headerKey, contentType = "date-header") {
                            MomentDateHeader(
                                dateGroup = group.dateGroup,
                                dateSubLabel = group.dateSubLabel,
                                onRefresh = onRefresh,
                                modifier = Modifier.padding(top = if (groupIndex == 0) 4.dp else 20.dp, bottom = 8.dp),
                            )
                        }
                        itemsIndexed(group.items, key = { _, it -> it.key }, contentType = { _, it -> if (it.kind == VisitKind.ROUTINE) "routine-row" else "moment-card" }) { itemIndex, item ->
                            val cardShape = segmentedCardShape(itemIndex, group.items.size, outer = 24.dp, inner = 6.dp)
                            // The clip open in this entry, if the one playing is any of its detections.
                            val playing = state.expandedEventId?.let { id -> item.eventFor(id) }
                            val clipsOpen = item.key in openEntries
                            val onToggleClips = {
                                openEntries = if (clipsOpen) openEntries - item.key else openEntries + item.key
                                justOpenedEntry = if (clipsOpen) null else item.key
                            }
                            val player = ClipPlayerState(
                                playingEventId = playing?.id,
                                request = if (playing != null) state.clipRequest else null,
                                posterUrl = if (playing != null) state.clipPosterUrl else null,
                                error = if (playing != null) state.clipError else null,
                                buffering = playing != null && state.clipBuffering,
                            )
                            if (item.kind == VisitKind.ROUTINE) {
                                RoutineRow(
                                    item = item,
                                    shape = cardShape,
                                    clipsOpen = clipsOpen,
                                    player = player,
                                    onToggleClips = onToggleClips,
                                    onPlay = onCardClick,
                                    onClipBuffering = onClipBuffering,
                                    onClipError = onClipError,
                                    onClipEnd = onClipEnd,
                                    onClipPauseToggle = onClipPauseToggle,
                                    onFullScreenClick = { playing?.let(onFullScreenClick) },
                                    onTagCar = onTagCar,
                                )
                            } else {
                                val isDownloading = downloadState.downloadingEventId == item.event.id
                                val downloadSucceeded = downloadState.resultEventId == item.event.id && downloadState.resultError == null
                                val downloadErrorMessage = downloadState.resultError.takeIf { downloadState.resultEventId == item.event.id }
                                MomentCard(
                                    item = item,
                                    shape = cardShape,
                                    clipsOpen = clipsOpen,
                                    player = player,
                                    isDownloading = isDownloading,
                                    downloadSucceeded = downloadSucceeded,
                                    downloadErrorMessage = downloadErrorMessage,
                                    onPlay = onCardClick,
                                    onToggleClips = onToggleClips,
                                    onClipBuffering = onClipBuffering,
                                    onClipError = onClipError,
                                    onClipEnd = onClipEnd,
                                    onClipPauseToggle = onClipPauseToggle,
                                    onDownloadClick = { onDownloadClick(item.event) },
                                    onFullScreenClick = { playing?.let(onFullScreenClick) },
                                    onTagCar = onTagCar,
                                    onNotAPerson = onNotAPerson,
                                    markingNotAPersonId = notAPersonState.markingEventId,
                                )
                            }
                        }
                    }
                    item(key = "feed-end", contentType = "feed-end") {
                        FeedEnd(hasOlder = state.hasOlder, loadingOlder = state.loadingOlder, onLoadOlder = onLoadOlder)
                    }
                }
            }
        }
    }
}

/** What the list keys a day's header on. */
private val MomentGroup.headerKey: String get() = "header-$dateGroup-$dateSubLabel"

/**
 * Keeps a reader who is at the very top of the feed at the very top when newer moments land
 * above what was its first entry.
 *
 * A lazy list holds its place by the key of the first item on screen, wherever that item moves
 * to, and so without this whatever lands above the top entry lands above the screen. That is
 * exactly what opening the tab did (2026-09-26): the feed opens on the device's cache — last
 * night's moments, under "Yesterday" — the first fetch brings this morning's in above them, and
 * the list kept "Yesterday" pinned under the chips with every new moment scrolled out of sight,
 * reading as a feed that had stopped loading. Someone who has scrolled down keeps their place.
 *
 * [topKey] is the key of the list's first item. The check runs as a side effect, after the new
 * items are composed but before the list measures them, so the position it reads is still the
 * one the reader was looking at; the request then wins over the list's own key lookup.
 */
@Composable
private fun StayAtTheTopForNewerMoments(listState: LazyListState, topKey: String) {
    val shown = remember { ShownTopKey() }
    SideEffect {
        val previous = shown.key
        shown.key = topKey
        val atTheTop = listState.firstVisibleItemIndex == 0 && listState.firstVisibleItemScrollOffset == 0
        if (previous != null && previous != topKey && atTheTop) listState.requestScrollToItem(0)
    }
}

/** The top key [StayAtTheTopForNewerMoments] last saw; a plain holder, since changing it must not recompose anything. */
private class ShownTopKey {
    var key: String? = null
}

/**
 * Asks for the next page once the last few items are on screen, so the feed reads as endless
 * rather than stopping at a button. Re-evaluated as pages land: a page whose cards the current
 * filter hides leaves the list where it was, still near the end, and the next is fetched — the
 * chip's answer to "any animals last week?" is to keep looking, not to say nothing.
 */
@Composable
private fun LoadOlderWhenNearTheEnd(listState: LazyListState, hasOlder: Boolean, loadingOlder: Boolean, onLoadOlder: () -> Unit) {
    val nearTheEnd by remember(listState) {
        derivedStateOf {
            val info = listState.layoutInfo
            val last = info.visibleItemsInfo.lastOrNull()?.index ?: -1
            last >= info.totalItemsCount - LOAD_OLDER_LOOKAHEAD
        }
    }
    val loadOlder by rememberUpdatedState(onLoadOlder)
    LaunchedEffect(nearTheEnd, hasOlder, loadingOlder) {
        if (nearTheEnd && hasOlder && !loadingOlder) loadOlder()
    }
}

/**
 * The list's last item: a spinner while the next page is on its way, a button when the reader
 * beat the lookahead to the end, and a full stop once the server has nothing older.
 */
@OptIn(ExperimentalMaterial3ExpressiveApi::class)
@Composable
private fun FeedEnd(hasOlder: Boolean, loadingOlder: Boolean, onLoadOlder: () -> Unit) {
    Box(modifier = Modifier.fillMaxWidth().padding(vertical = 16.dp), contentAlignment = Alignment.Center) {
        when {
            loadingOlder -> LoadingIndicator(modifier = Modifier.size(32.dp))

            hasOlder -> FilledTonalButton(onClick = onLoadOlder, shapes = ButtonDefaults.shapes()) {
                Text(stringResource(Res.string.moments_feed_load_older))
            }

            else -> Text(
                text = stringResource(Res.string.moments_feed_end),
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

@OptIn(ExperimentalMaterial3ExpressiveApi::class)
@Composable
private fun EmptyMoments(
    category: MomentCategory,
    unfamiliarOnly: Boolean,
    cameraLabel: String?,
    historyDayLabel: String?,
    hasError: Boolean,
    hasOlder: Boolean,
    loadingOlder: Boolean,
    onLoadOlder: () -> Unit,
    modifier: Modifier = Modifier,
) {
    // The feed is deliberately quiet: on a camera with zones, a detection only appears when it
    // happened in a zone whose movement list includes it, or when Frigate recognised who or
    // what it was. Say so, rather than looking broken.
    val kind = stringResource(category.emptyKind(unfamiliarOnly))
    val message = when {
        hasError -> stringResource(Res.string.moments_empty_error)

        // A window into the past that came up empty is a different fact from a quiet feed: the
        // pages fetched so far had none, and there may be more below.
        historyDayLabel != null && hasOlder -> if (cameraLabel != null) {
            stringResource(Res.string.moments_empty_history_more_on_camera, kind, cameraLabel, historyDayLabel)
        } else {
            stringResource(Res.string.moments_empty_history_more, kind, historyDayLabel)
        }

        historyDayLabel != null -> if (cameraLabel != null) {
            stringResource(Res.string.moments_empty_history_on_camera, kind, cameraLabel, historyDayLabel)
        } else {
            stringResource(Res.string.moments_empty_history, kind, historyDayLabel)
        }

        category != MomentCategory.ALL || unfamiliarOnly -> if (cameraLabel != null) {
            stringResource(Res.string.moments_empty_filtered_on_camera, kind, cameraLabel)
        } else {
            stringResource(Res.string.moments_empty_filtered, kind)
        }

        cameraLabel != null -> stringResource(Res.string.moments_empty_camera, cameraLabel)

        else -> stringResource(Res.string.moments_empty_nothing)
    }
    Box(modifier = modifier.padding(bottom = bottomNavClearance()), contentAlignment = Alignment.Center) {
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(
                text = message,
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(horizontal = 24.dp),
            )
            // A filter can empty the loaded pages without the server being out of moments: offer
            // the next page rather than leaving a wall the reader can't see past.
            when {
                loadingOlder -> LoadingIndicator(modifier = Modifier.size(32.dp))

                hasOlder -> FilledTonalButton(onClick = onLoadOlder, shapes = ButtonDefaults.shapes()) {
                    Text(stringResource(Res.string.moments_empty_look_further))
                }
            }
        }
    }
}

/**
 * The calendar at the end of the filter row: tapping it picks a day to open the feed at. Live
 * it is just the icon, the width the chips can spare; once a day is picked it names the day
 * ([dayLabel], null while live) and grows a close that returns the feed to now.
 */
@OptIn(ExperimentalMaterial3ExpressiveApi::class)
@Composable
private fun HistoryChip(dayLabel: String?, onClick: () -> Unit, onClear: () -> Unit) {
    val selected = dayLabel != null
    val shape = if (selected) RoundedCornerShape(12.dp) else CircleShape
    val containerColor = if (selected) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surfaceContainerHigh
    val contentColor = if (selected) MaterialTheme.colorScheme.onPrimaryContainer else MaterialTheme.colorScheme.onSurface
    Row(
        modifier = Modifier
            .clip(shape)
            .background(containerColor, shape)
            .clickable(onClick = onClick)
            .padding(start = if (selected) 14.dp else 10.dp, end = if (selected) 8.dp else 10.dp, top = 8.dp, bottom = 8.dp),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            imageVector = Icons.Filled.CalendarMonth,
            contentDescription = if (selected) null else stringResource(Res.string.moments_history_pick_day),
            tint = contentColor,
            modifier = Modifier.width(18.dp).aspectRatio(1f),
        )
        if (dayLabel != null) {
            Text(
                text = stringResource(Res.string.moments_history_from, dayLabel),
                style = MaterialTheme.typography.labelMediumEmphasized,
                color = contentColor,
            )
        }
        if (selected) {
            Icon(
                imageVector = Icons.Filled.Close,
                contentDescription = stringResource(Res.string.moments_history_back_to_latest),
                tint = contentColor,
                modifier = Modifier
                    .clip(CircleShape)
                    .clickable(onClick = onClear)
                    .padding(2.dp)
                    .width(16.dp)
                    .aspectRatio(1f),
            )
        }
    }
}

/**
 * Material's calendar, limited to today and earlier: there are no detections from tomorrow.
 * The picker works in UTC-midnight millis ([initialDayUtcMillis] included; null starts it on
 * today), so the chosen day is read back in UTC — reading it in the local zone would shift it
 * a day west of Greenwich.
 */
@OptIn(ExperimentalMaterial3Api::class, ExperimentalTime::class)
@Composable
private fun MomentDayPicker(initialDayUtcMillis: Long?, onPick: (LocalDate) -> Unit, onDismiss: () -> Unit) {
    val today = remember { Clock.System.now().toLocalDateTime(TimeZone.currentSystemDefault()).date }
    val todayUtcMillis = remember(today) { today.atStartOfDayIn(TimeZone.UTC).toEpochMilliseconds() }
    val pickerState = rememberDatePickerState(
        initialSelectedDateMillis = initialDayUtcMillis ?: todayUtcMillis,
        selectableDates = remember(todayUtcMillis) {
            object : SelectableDates {
                override fun isSelectableDate(utcTimeMillis: Long): Boolean = utcTimeMillis <= todayUtcMillis

                override fun isSelectableYear(year: Int): Boolean = year <= today.year
            }
        },
    )
    DatePickerDialog(
        onDismissRequest = onDismiss,
        confirmButton = {
            TextButton(
                onClick = {
                    val millis = pickerState.selectedDateMillis ?: return@TextButton
                    onPick(Instant.fromEpochMilliseconds(millis).toLocalDateTime(TimeZone.UTC).date)
                },
                enabled = pickerState.selectedDateMillis != null,
            ) { Text(stringResource(Res.string.moments_history_show)) }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(Res.string.common_cancel)) } },
    ) {
        DatePicker(state = pickerState)
    }
}

/**
 * Which camera the feed shows. The chip names the camera once one is picked ([selectedCameraLabel],
 * null for every camera) and fills in, so a narrowed feed never passes for the whole one.
 */
@Composable
private fun CameraFilterChip(
    cameras: List<MomentCameraOption>,
    selectedCameraName: String?,
    selectedCameraLabel: String?,
    onSelect: (String?) -> Unit,
) {
    val allCameras = stringResource(Res.string.moments_filter_all_cameras)
    FilterMenuChip(
        label = selectedCameraLabel ?: allCameras,
        icon = Icons.Filled.Videocam,
        active = selectedCameraName != null,
        menuDescription = stringResource(Res.string.moments_filter_by_camera),
    ) { dismiss ->
        FilterMenuItem(label = allCameras, icon = null, checked = selectedCameraName == null) {
            dismiss()
            onSelect(null)
        }
        cameras.forEach { camera ->
            FilterMenuItem(label = camera.displayName, icon = Icons.Filled.Videocam, checked = camera.name == selectedCameraName) {
                dismiss()
                onSelect(camera.name)
            }
        }
    }
}

/**
 * What kind of detection the feed shows: everything, or just people, vehicles or animals — and,
 * beneath them, whether to leave out what Frigate recognised. "Unfamiliar only" is a switch that
 * sits alongside the type rather than one more type, so "unfamiliar people" is one pick away, and
 * the chip names both ("Unfamiliar people") so the narrowing never goes unseen.
 */
@Composable
private fun CategoryFilterChip(
    selected: MomentCategory,
    unfamiliarOnly: Boolean,
    onSelect: (MomentCategory) -> Unit,
    onUnfamiliarOnlyChange: (Boolean) -> Unit,
) {
    FilterMenuChip(
        label = stringResource(if (unfamiliarOnly) selected.unfamiliarLabel else selected.label),
        icon = selected.icon ?: Icons.Filled.PersonSearch.takeIf { unfamiliarOnly },
        active = selected != MomentCategory.ALL || unfamiliarOnly,
        menuDescription = stringResource(Res.string.moments_filter_by_type),
    ) { dismiss ->
        MomentCategory.entries.forEach { category ->
            FilterMenuItem(label = stringResource(category.label), icon = category.icon, checked = category == selected) {
                dismiss()
                onSelect(category)
            }
        }
        HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.2f))
        FilterMenuItem(label = stringResource(Res.string.moments_filter_unfamiliar_only), icon = Icons.Filled.PersonSearch, checked = unfamiliarOnly) {
            dismiss()
            onUnfamiliarOnlyChange(!unfamiliarOnly)
        }
    }
}

/**
 * A pill that opens a menu of one filter's options: it shows the option in force, filled when
 * that option narrows the feed ([active]) and outlined when it doesn't. [menu] gets a dismiss to
 * call as an item is picked.
 */
@OptIn(ExperimentalMaterial3ExpressiveApi::class)
@Composable
private fun FilterMenuChip(
    label: String,
    icon: ImageVector?,
    active: Boolean,
    menuDescription: String,
    menu: @Composable (dismiss: () -> Unit) -> Unit,
) {
    var expanded by remember { mutableStateOf(false) }
    val shape = if (active) RoundedCornerShape(12.dp) else CircleShape
    val containerColor = if (active) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surfaceContainerHigh
    val contentColor = if (active) MaterialTheme.colorScheme.onPrimaryContainer else MaterialTheme.colorScheme.onSurface
    val chevronRotation by animateFloatAsState(
        targetValue = if (expanded) 180f else 0f,
        animationSpec = MaterialTheme.motionScheme.fastSpatialSpec(),
        label = "filter-chevron",
    )
    Box {
        Row(
            modifier = Modifier
                .clip(shape)
                .background(containerColor, shape)
                .clickable(onClickLabel = menuDescription) { expanded = true }
                .padding(start = if (icon != null) 12.dp else 16.dp, end = 8.dp, top = 8.dp, bottom = 8.dp),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (icon != null) {
                Icon(
                    imageVector = icon,
                    contentDescription = null,
                    tint = contentColor,
                    modifier = Modifier.width(18.dp).aspectRatio(1f),
                )
            }
            // A camera name too long for a line gives way to an ellipsis, keeping the arrow in view.
            Text(
                text = label,
                style = if (active) MaterialTheme.typography.labelMediumEmphasized else MaterialTheme.typography.labelMedium,
                color = contentColor,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f, fill = false),
            )
            Icon(
                imageVector = Icons.Filled.ArrowDropDown,
                contentDescription = null,
                tint = contentColor,
                modifier = Modifier
                    .width(18.dp)
                    .aspectRatio(1f)
                    .graphicsLayer { rotationZ = chevronRotation },
            )
        }
        DropdownMenu(
            expanded = expanded,
            onDismissRequest = { expanded = false },
            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh,
            shape = RoundedCornerShape(20.dp),
        ) {
            menu { expanded = false }
        }
    }
}

/** One option in a filter's menu, ticked when it's the one in force. */
@Composable
private fun FilterMenuItem(label: String, icon: ImageVector?, checked: Boolean, onClick: () -> Unit) {
    DropdownMenuItem(
        text = { Text(text = label, style = MaterialTheme.typography.labelLarge) },
        leadingIcon = icon?.let {
            { Icon(imageVector = it, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant) }
        },
        trailingIcon = if (checked) {
            { Icon(imageVector = Icons.Filled.Check, contentDescription = stringResource(Res.string.moments_filter_selected), tint = MaterialTheme.colorScheme.primary) }
        } else {
            null
        },
        onClick = onClick,
    )
}

@OptIn(ExperimentalMaterial3ExpressiveApi::class)
@Composable
private fun MomentDateHeader(
    dateGroup: UiText,
    dateSubLabel: UiText,
    onRefresh: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val refreshAction = stringResource(Res.string.moments_refresh_action)
    Row(
        // A heading, so a screen reader can jump between days; and where it offers the refresh the
        // pull gives everyone else, since a screen reader only offers the actions of the node it's on.
        modifier = modifier.fillMaxWidth().semantics(mergeDescendants = true) {
            heading()
            customActions = listOf(
                CustomAccessibilityAction(refreshAction) {
                    onRefresh()
                    true
                },
            )
        },
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(text = dateGroup.resolve(), style = MaterialTheme.typography.headlineSmallEmphasized, color = MaterialTheme.colorScheme.onSurface)
        Text(
            text = dateSubLabel.resolve().uppercase(),
            style = MaterialTheme.typography.labelSmallEmphasized,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier
                .background(MaterialTheme.colorScheme.surfaceContainerHigh, CircleShape)
                .padding(horizontal = 10.dp, vertical = 4.dp),
        )
    }
}

/** The most of the window's height a card's inline player takes. */
private const val INLINE_PLAYER_MAX_HEIGHT_FRACTION = 0.6f

/** Whether [eventId] is this entry's detection or one of its clips. */
private fun MomentItem.plays(eventId: String): Boolean = eventFor(eventId) != null

/** This entry's detection with [eventId], its lead or one of its clips; null when it holds none. */
private fun MomentItem.eventFor(eventId: String): MomentEvent? =
    if (event.id == eventId) event else clips.firstOrNull { it.event.id == eventId }?.event

/**
 * The inline player's side of [MomentsUiState], handed only to the entry whose detection is
 * playing: every other entry gets the idle one, so opening a clip recomposes one card, not the feed.
 */
@Immutable
private data class ClipPlayerState(
    /** The detection playing in this entry; null when none of its detections is. */
    val playingEventId: String? = null,
    val request: PlayerRequest? = null,
    val posterUrl: String? = null,
    val error: UiText? = null,
    val buffering: Boolean = false,
)

/**
 * Scrolls the entry [entryKey] up as it grows, until its bottom clears the floating nav, for a
 * moment after [trigger] changes. Opening the clip of the last card on screen used to unfold the
 * player beneath the nav, where it played unseen; this follows the expansion as it animates. It
 * never lifts the entry's top above the list's, and gives way to the reader's own scrolling.
 */
@Composable
private fun KeepGrowingEntryInView(listState: LazyListState, trigger: String?, entryKey: String?) {
    LaunchedEffect(trigger) {
        if (trigger == null || entryKey == null) return@LaunchedEffect
        withTimeoutOrNull(REVEAL_WINDOW_MS) {
            snapshotFlow {
                val info = listState.layoutInfo
                val entry = info.visibleItemsInfo.firstOrNull { it.key == entryKey } ?: return@snapshotFlow 0
                val overflow = entry.offset + entry.size - (info.viewportEndOffset - info.afterContentPadding)
                overflow.coerceAtMost(entry.offset).coerceAtLeast(0)
            }.collect { overflow -> if (overflow > 0) listState.scrollBy(overflow.toFloat()) }
        }
    }
}

/** One entry as the feed draws it, closed or opened onto its clips, with nothing playing: for previews. */
@Composable
internal fun MomentEntryPreview(item: MomentItem, clipsOpen: Boolean) {
    MomentCard(
        item = item,
        clipsOpen = clipsOpen,
        player = ClipPlayerState(),
        isDownloading = false,
        downloadSucceeded = false,
        downloadErrorMessage = null,
        onPlay = {},
        onToggleClips = {},
        onClipBuffering = {},
        onClipError = {},
        onClipEnd = {},
        onClipPauseToggle = {},
        onDownloadClick = {},
        onFullScreenClick = {},
        onTagCar = {},
    )
}

/**
 * A detection, or a visit of several, as a card: the thumbnail beside what, when and where, and
 * the whole top of the card plays the clip — the thumbnail's play icon is only the hint. A visit
 * adds its clip count, which opens a list of the clips so any one of them can be played.
 */
@Composable
private fun MomentCard(
    item: MomentItem,
    clipsOpen: Boolean,
    player: ClipPlayerState,
    isDownloading: Boolean,
    downloadSucceeded: Boolean,
    downloadErrorMessage: UiText?,
    onPlay: (MomentEvent) -> Unit,
    onToggleClips: () -> Unit,
    onClipBuffering: (Boolean) -> Unit,
    onClipError: () -> Unit,
    onClipEnd: () -> Unit,
    onClipPauseToggle: () -> Unit,
    onDownloadClick: () -> Unit,
    onFullScreenClick: () -> Unit,
    onTagCar: (MomentEvent) -> Unit,
    shape: RoundedCornerShape = RoundedCornerShape(24.dp),
    onNotAPerson: (MomentEvent) -> Unit = {},
    markingNotAPersonId: String? = null,
) {
    val extraColors = LocalFrigateExtraColors.current
    val event = item.event
    val p = item.presentation
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(shape)
            .background(MaterialTheme.colorScheme.surfaceContainer),
    ) {
        // Intrinsic height so the preview can fill whatever the details beside it come to:
        // a 16:9 band left the frame barely half the card's height, and squeezing Frigate's
        // roughly square object thumbnail into it cropped the detection down to a sliver.
        Row(
            modifier = Modifier
                .height(IntrinsicSize.Min)
                .clickable(
                    enabled = event.hasClip,
                    onClickLabel = stringResource(if (player.playingEventId == event.id) Res.string.moments_close_clip else Res.string.moments_play_clip),
                ) { onPlay(event) },
        ) {
            Box(
                modifier = Modifier
                    .width(THUMBNAIL_WIDTH)
                    // The floor is for the shortest card (no second line of detail); every
                    // other card is taller than this and the frame grows with it.
                    .defaultMinSize(minHeight = THUMBNAIL_MIN_HEIGHT)
                    .fillMaxHeight()
                    .background(MaterialTheme.colorScheme.surfaceContainerHigh),
                contentAlignment = Alignment.Center,
            ) {
                MomentThumbnail(url = item.thumbnailUrl, eventId = event.id, inProgress = event.isInProgress)
                if (event.hasClip) {
                    // The play icon has the frame to itself. The download used to sit in the
                    // top-right corner here, close enough on a thumbnail this narrow to read as
                    // one cluster with it; it now lives on the details' bottom row.
                    Icon(
                        imageVector = Icons.Filled.PlayArrow,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.onSurface,
                        modifier = Modifier.size(32.dp).background(extraColors.glassFill, CircleShape).padding(4.dp),
                    )
                }
                if (p.durationLabel != null) {
                    Row(
                        modifier = Modifier
                            .align(Alignment.BottomEnd)
                            .padding(6.dp)
                            .background(extraColors.glassFill, RoundedCornerShape(6.dp))
                            .padding(horizontal = 6.dp, vertical = 2.dp),
                        horizontalArrangement = Arrangement.spacedBy(2.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(
                            imageVector = Icons.Filled.Videocam,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.onSurface,
                            modifier = Modifier.width(12.dp).aspectRatio(1f),
                        )
                        Text(text = p.durationLabel, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurface)
                    }
                } else if (event.isInProgress) {
                    Row(
                        modifier = Modifier
                            .align(Alignment.BottomEnd)
                            .padding(6.dp)
                            .background(extraColors.glassFill, RoundedCornerShape(6.dp))
                            .padding(horizontal = 6.dp, vertical = 2.dp),
                        horizontalArrangement = Arrangement.spacedBy(4.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        PulsingDot(color = MaterialTheme.colorScheme.error, size = 6.dp, pulsing = true)
                        Text(text = stringResource(Res.string.moments_live_badge), style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurface)
                    }
                }
            }

            Column(
                modifier = Modifier.weight(1f).padding(16.dp),
                verticalArrangement = Arrangement.SpaceBetween,
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    // The title has the width to itself: the time used to share its line and cut
                    // a car's name down to "Andrew's Tesla on the…". The time leads the line below
                    // instead, where a long place name gives way to it rather than the other way round.
                    Text(
                        text = p.title.resolve(),
                        style = MaterialTheme.typography.labelLarge,
                        color = MaterialTheme.colorScheme.onSurface,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Text(
                        text = p.whenAndWhere.resolve(),
                        style = MaterialTheme.typography.bodyMedium.copy(fontSize = 14.sp),
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        // A visit across cameras is placed by both, "Front Yard → Front Door", which
                        // beside a time range doesn't fit a phone's line: it may take a second.
                        maxLines = if (item.cameras.isEmpty()) 1 else 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                    p.sightingsLabel?.let {
                        Text(
                            text = it.resolve(),
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.secondary,
                            maxLines = 1,
                        )
                    }
                    p.clipCountLabel?.let { ClipsToggle(label = it.resolve(), open = clipsOpen, onClick = onToggleClips) }
                }
                // The badge and the clip's download share the card's bottom line, at opposite
                // ends, where the download has room of its own instead of crowding the thumbnail.
                // An unnamed car's tag follows the badge that calls it just "car".
                Row(
                    modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                        Box(
                            modifier = Modifier
                                .background(MaterialTheme.colorScheme.surfaceVariant, RoundedCornerShape(50))
                                .padding(horizontal = 8.dp, vertical = 4.dp),
                        ) {
                            Text(
                                text = p.badgeLabel.resolve().uppercase(),
                                style = MaterialTheme.typography.labelSmall.copy(fontSize = 10.sp),
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                        if (item.canTagCar) TagCarButton(onClick = { onTagCar(event) })
                        if (item.canMarkNotPerson) NotAPersonButton(onClick = { onNotAPerson(event) }, marking = markingNotAPersonId == event.id)
                    }
                    if (event.hasClip) {
                        DownloadButton(
                            isDownloading = isDownloading,
                            succeeded = downloadSucceeded,
                            errorMessage = downloadErrorMessage,
                            onClick = onDownloadClick,
                        )
                    }
                }
            }
        }

        if (item.clips.isNotEmpty()) {
            AnimatedVisibility(visible = clipsOpen) {
                MomentClipList(item = item, playingEventId = player.playingEventId, onPlay = onPlay, onTagCar = onTagCar, onNotAPerson = onNotAPerson)
            }
        }

        // The clip opens beneath the card rather than navigating away, so the feed stays in place.
        AnimatedVisibility(visible = player.playingEventId != null) {
            InlineClipPlayer(
                player = player,
                onClipBuffering = onClipBuffering,
                onClipError = onClipError,
                onClipEnd = onClipEnd,
                onTogglePause = onClipPauseToggle,
                onFullScreenClick = onFullScreenClick,
            )
        }
    }
}

/**
 * A household car's comings and goings, folded into one quiet row: "Andrew's Tesla came and went
 * 6×", the span and the cameras. No thumbnail and no badge — the family's own car doing what it
 * does every day is the least of the feed's news. A tap lists the sightings, any of which plays.
 */
@Composable
private fun RoutineRow(
    item: MomentItem,
    clipsOpen: Boolean,
    player: ClipPlayerState,
    onToggleClips: () -> Unit,
    onPlay: (MomentEvent) -> Unit,
    onClipBuffering: (Boolean) -> Unit,
    onClipError: () -> Unit,
    onClipEnd: () -> Unit,
    onClipPauseToggle: () -> Unit,
    onFullScreenClick: () -> Unit,
    onTagCar: (MomentEvent) -> Unit,
    shape: RoundedCornerShape = RoundedCornerShape(24.dp),
) {
    val p = item.presentation
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(shape)
            .background(MaterialTheme.colorScheme.surfaceContainerLow),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .clickable(onClickLabel = stringResource(if (clipsOpen) Res.string.moments_hide_sightings else Res.string.moments_show_sightings), onClick = onToggleClips)
                .padding(horizontal = 16.dp, vertical = 12.dp),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(
                modifier = Modifier.size(32.dp).background(MaterialTheme.colorScheme.surfaceVariant, CircleShape),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = Icons.Filled.DirectionsCar,
                    contentDescription = null,
                    tint = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.size(18.dp),
                )
            }
            Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(
                    text = p.title.resolve(),
                    style = MaterialTheme.typography.labelLarge,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = p.whenAndWhere.resolve(),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            Icon(
                imageVector = if (clipsOpen) Icons.Filled.ExpandLess else Icons.Filled.ExpandMore,
                contentDescription = null,
                tint = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.size(20.dp),
            )
        }
        AnimatedVisibility(visible = clipsOpen) {
            MomentClipList(item = item, playingEventId = player.playingEventId, onPlay = onPlay, onTagCar = onTagCar)
        }
        AnimatedVisibility(visible = player.playingEventId != null) {
            InlineClipPlayer(
                player = player,
                onClipBuffering = onClipBuffering,
                onClipError = onClipError,
                onClipEnd = onClipEnd,
                onTogglePause = onClipPauseToggle,
                onFullScreenClick = onFullScreenClick,
            )
        }
    }
}

/** "5 clips ▾": what a visit folds together, and the way to list them. */
@Composable
private fun ClipsToggle(label: String, open: Boolean, onClick: () -> Unit) {
    Row(
        modifier = Modifier
            .clip(RoundedCornerShape(50))
            .clickable(onClickLabel = stringResource(if (open) Res.string.moments_hide_clips else Res.string.moments_show_clips), onClick = onClick)
            .padding(vertical = 2.dp),
        horizontalArrangement = Arrangement.spacedBy(2.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(text = label, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.secondary)
        Icon(
            imageVector = if (open) Icons.Filled.ExpandLess else Icons.Filled.ExpandMore,
            contentDescription = null,
            tint = MaterialTheme.colorScheme.secondary,
            modifier = Modifier.size(16.dp),
        )
    }
}

/**
 * A folded entry's detections, oldest first, one row each; a tap plays that one, the one playing is
 * marked. A clip of a car nobody named can be tagged from its row: a visit can hold several cars.
 *
 * Every row is the 48dp of a touch target tall, rather than sized by its padding, so a row with
 * the tag's button in it is no taller than the rest; and when any row has one, the others keep its
 * space, so the durations still line up.
 */
@Composable
private fun MomentClipList(
    item: MomentItem,
    playingEventId: String?,
    onPlay: (MomentEvent) -> Unit,
    onTagCar: (MomentEvent) -> Unit,
    onNotAPerson: (MomentEvent) -> Unit = {},
) {
    val anyTaggable = item.clips.any { it.canTagCar || it.canMarkNotPerson }
    val playLabel = stringResource(Res.string.moments_play_clip)
    val closeLabel = stringResource(Res.string.moments_close_clip)
    Column(modifier = Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp)) {
        item.clips.forEach { clip ->
            val playing = clip.event.id == playingEventId
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(12.dp))
                    .clickable(enabled = clip.event.hasClip, onClickLabel = if (playing) closeLabel else playLabel) { onPlay(clip.event) }
                    .heightIn(min = CLIP_ROW_MIN_HEIGHT)
                    .padding(horizontal = 8.dp),
                horizontalArrangement = Arrangement.spacedBy(12.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(
                    imageVector = if (playing) Icons.Filled.GraphicEq else Icons.Filled.PlayArrow,
                    contentDescription = null,
                    tint = if (playing) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.size(18.dp),
                )
                Text(text = clip.timeLabel.resolve(), style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurface)
                // Which camera, in a visit seen on more than one: the yard's clip, then the door's.
                clip.cameraLabel?.let { camera ->
                    Text(text = camera, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary, maxLines = 1)
                }
                Text(
                    text = clip.title.resolve(),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                Text(
                    text = clip.durationLabel ?: stringResource(Res.string.moments_live_badge),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                if (clip.canTagCar) {
                    // A full-size touch target around a glyph the row's size: the icon stays 16dp,
                    // and the ripple is an icon button's 40dp circle, inside the row.
                    Box(
                        modifier = Modifier
                            .size(CLIP_ROW_MIN_HEIGHT)
                            .clickable(
                                interactionSource = null,
                                indication = ripple(bounded = false, radius = 20.dp),
                                role = Role.Button,
                                onClick = { onTagCar(clip.event) },
                            ),
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            imageVector = Icons.Filled.Sell,
                            contentDescription = stringResource(Res.string.moments_tag_this_car),
                            tint = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.size(16.dp),
                        )
                    }
                } else if (clip.canMarkNotPerson) {
                    Box(
                        modifier = Modifier
                            .size(CLIP_ROW_MIN_HEIGHT)
                            .clickable(
                                interactionSource = null,
                                indication = ripple(bounded = false, radius = 20.dp),
                                role = Role.Button,
                                onClick = { onNotAPerson(clip.event) },
                            ),
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            imageVector = Icons.Filled.PersonOff,
                            contentDescription = stringResource(Res.string.moments_not_a_person),
                            tint = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.size(16.dp),
                        )
                    }
                } else if (anyTaggable) {
                    Spacer(modifier = Modifier.size(CLIP_ROW_MIN_HEIGHT))
                }
            }
        }
    }
}

/**
 * The card-width player a card opens beneath itself, with the way out to the full-width one.
 *
 * 16:9 across the card, unless that would be most of the window's height (a card on a phone on
 * its side is wider than the window is tall): then the picture is as tall as
 * [INLINE_PLAYER_MAX_HEIGHT_FRACTION] of the window allows, centred in the card's width, so the
 * card it belongs to is still in sight above it.
 */
@OptIn(ExperimentalMaterial3ExpressiveApi::class)
@Composable
private fun InlineClipPlayer(
    player: ClipPlayerState,
    onClipBuffering: (Boolean) -> Unit,
    onClipError: () -> Unit,
    onClipEnd: () -> Unit,
    onTogglePause: () -> Unit,
    onFullScreenClick: () -> Unit,
) {
    // Paused by a tap on the picture, or come to rest at the clip's end.
    val paused = player.request?.playWhenReady == false
    Box(
        modifier = Modifier
            .fillMaxWidth()
            .background(MaterialTheme.colorScheme.surfaceContainerHigh)
            .wrapContentWidth()
            .heightIn(max = windowHeight() * INLINE_PLAYER_MAX_HEIGHT_FRACTION)
            .fitVideo()
            // A tap on the picture pauses it and plays it on, as on any video; the full-screen
            // button over it keeps its own tap.
            .clickable(
                enabled = player.request != null && player.error == null,
                onClickLabel = stringResource(if (paused) Res.string.moments_clip_resume else Res.string.moments_clip_pause),
                onClick = onTogglePause,
            ),
        contentAlignment = Alignment.Center,
    ) {
        // Error is checked before the player: an error that lands after the request was set
        // must win, or it would be masked behind a player that never paints a frame.
        when {
            player.error != null -> Text(player.error.resolve(), style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.error)

            player.request != null -> {
                // Keyed by event so collapsing and reopening, or scrolling the card away and
                // back, rebinds to the same player (paused where it was) instead of reloading.
                CameraStreamPlayer(
                    request = player.request,
                    modifier = Modifier.fillMaxSize(),
                    playerKey = "event:${player.playingEventId}",
                    onPositionChanged = {},
                    onBufferingChanged = onClipBuffering,
                    // A visit plays on into its next clip; anything else stops on its last frame.
                    onPlaybackEnded = onClipEnd,
                    onPlaybackError = onClipError,
                )
                // Drawn after the player so it sits on top of the poster, which stays until the first frame.
                if (player.buffering) {
                    ContainedLoadingIndicator(
                        containerColor = MaterialTheme.colorScheme.surfaceContainerHigh.copy(alpha = 0.88f),
                        indicatorColor = MaterialTheme.colorScheme.primary,
                    )
                } else if (paused) {
                    // The same play badge as the card's thumbnail: the picture is waiting for a tap.
                    Icon(
                        imageVector = Icons.Filled.PlayArrow,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.onSurface,
                        modifier = Modifier.size(48.dp).background(MaterialTheme.colorScheme.surfaceContainerHigh.copy(alpha = 0.9f), CircleShape).padding(8.dp),
                    )
                }
            }

            else -> {
                // The clip URL is still being resolved, but the frame at the event's start is
                // already known — show it now so the box never opens empty.
                if (player.posterUrl != null) {
                    // FillBounds to match the player's own poster and video (see CameraStreamPlayer),
                    // so the hand-over to the player doesn't shift the picture.
                    AsyncImage(
                        model = player.posterUrl,
                        contentDescription = null,
                        contentScale = ContentScale.FillBounds,
                        modifier = Modifier.fillMaxSize(),
                    )
                }
                ContainedLoadingIndicator(
                    containerColor = MaterialTheme.colorScheme.surfaceContainerHigh.copy(alpha = 0.88f),
                    indicatorColor = MaterialTheme.colorScheme.primary,
                )
            }
        }

        // Last in the box so it sits over the player, and offered even while the clip is
        // still loading or failed: the detail screen plays the camera's recording from
        // this moment, which is a way through when the event's own clip won't play.
        FullScreenButton(
            onClick = onFullScreenClick,
            modifier = Modifier.align(Alignment.TopEnd).padding(8.dp),
        )
    }
}

/** Leaves the card-sized player for the camera's detail screen, at this moment's place in the recording. */
@OptIn(ExperimentalMaterial3ExpressiveApi::class)
@Composable
private fun FullScreenButton(onClick: () -> Unit, modifier: Modifier = Modifier) {
    FilledTonalIconButton(
        onClick = onClick,
        shapes = IconButtonDefaults.shapes(),
        colors = IconButtonDefaults.filledTonalIconButtonColors(
            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh.copy(alpha = 0.88f),
            contentColor = MaterialTheme.colorScheme.onSurface,
        ),
        modifier = modifier.size(36.dp),
    ) {
        Icon(
            imageVector = Icons.Filled.Fullscreen,
            contentDescription = stringResource(Res.string.moments_play_full_screen),
            modifier = Modifier.size(20.dp),
        )
    }
}

/** The card's download control: Expressive morphing button with wavy progress while downloading, settling into secondaryContainer on success. */
@OptIn(ExperimentalMaterial3ExpressiveApi::class)
@Composable
private fun DownloadButton(
    isDownloading: Boolean,
    succeeded: Boolean,
    errorMessage: UiText?,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val containerColor = when {
        succeeded -> MaterialTheme.colorScheme.secondaryContainer
        errorMessage != null -> MaterialTheme.colorScheme.errorContainer
        else -> MaterialTheme.colorScheme.surfaceContainerHigh
    }
    val contentColor = when {
        succeeded -> MaterialTheme.colorScheme.onSecondaryContainer
        errorMessage != null -> MaterialTheme.colorScheme.onErrorContainer
        else -> MaterialTheme.colorScheme.onSurfaceVariant
    }
    FilledTonalIconButton(
        onClick = onClick,
        enabled = !isDownloading,
        shapes = IconButtonDefaults.shapes(),
        colors = IconButtonDefaults.filledTonalIconButtonColors(
            containerColor = containerColor,
            contentColor = contentColor,
            disabledContainerColor = MaterialTheme.colorScheme.surfaceContainerHigh,
            disabledContentColor = MaterialTheme.colorScheme.primary,
        ),
        modifier = modifier.size(36.dp),
    ) {
        when {
            isDownloading -> CircularWavyProgressIndicator(
                modifier = Modifier.size(18.dp),
                color = MaterialTheme.colorScheme.primary,
            )

            succeeded -> Icon(
                imageVector = Icons.Filled.Check,
                contentDescription = stringResource(Res.string.moments_downloaded),
                modifier = Modifier.size(18.dp),
            )

            errorMessage != null -> Icon(
                imageVector = Icons.Filled.ErrorOutline,
                contentDescription = stringResource(Res.string.moments_download_failed, errorMessage.resolve()),
                modifier = Modifier.size(18.dp),
            )

            else -> Icon(
                imageVector = Icons.Filled.Download,
                contentDescription = stringResource(Res.string.moments_download_clip),
                modifier = Modifier.size(18.dp),
            )
        }
    }
}

/**
 * Coil goes through the app's shared Ktor client (see App.kt), which carries Frigate's session
 * cookie — that is what lets this hit the authenticated thumbnail endpoint.
 *
 * A BoxScope so the image can take the frame with matchParentSize rather than fillMaxSize: the
 * frame's height is the card's intrinsic height, and a child sized to the fetched bitmap would
 * be measured into that — a large thumbnail would then stretch the card to its pixel height.
 * matchParentSize is measured against the frame after the frame is sized, so it cannot.
 */
@Composable
private fun BoxScope.MomentThumbnail(url: String?, eventId: String, inProgress: Boolean) {
    if (url == null) {
        Icon(
            imageVector = Icons.Filled.Videocam,
            contentDescription = null,
            tint = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.4f),
            modifier = Modifier.width(32.dp).aspectRatio(1f),
        )
        return
    }
    // Cached by the detection, not the route-bearing URL, and fetched afresh once it has ended (see eventThumbnailRequest).
    val platformContext = LocalPlatformContext.current
    val request = remember(platformContext, url, eventId, inProgress) { eventThumbnailRequest(platformContext, url, eventId, inProgress) }
    AsyncImage(
        model = request,
        contentDescription = null,
        contentScale = ContentScale.Crop,
        modifier = Modifier.matchParentSize(),
    )
}
