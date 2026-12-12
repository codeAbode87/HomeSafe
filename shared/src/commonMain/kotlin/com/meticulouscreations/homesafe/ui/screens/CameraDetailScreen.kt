package com.meticulouscreations.homesafe.ui.screens

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.EnterExitState
import androidx.compose.animation.ExperimentalSharedTransitionApi
import androidx.compose.animation.SharedTransitionScope
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.CropFree
import androidx.compose.material.icons.filled.DirectionsCar
import androidx.compose.material.icons.filled.FastForward
import androidx.compose.material.icons.filled.FastRewind
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.PictureInPictureAlt
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.QueryStats
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material.icons.filled.SkipPrevious
import androidx.compose.material.icons.filled.Videocam
import androidx.compose.material.icons.filled.VideocamOff
import androidx.compose.material3.ButtonGroupDefaults
import androidx.compose.material3.ContainedLoadingIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3ExpressiveApi
import androidx.compose.material3.FilledTonalIconButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.ToggleButton
import androidx.compose.material3.ToggleButtonDefaults
import androidx.compose.material3.ToggleButtonShapes
import androidx.compose.runtime.Composable
import androidx.compose.runtime.IntState
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.AbsoluteAlignment
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.layout
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalAccessibilityManager
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.dp
import androidx.compose.ui.util.lerp
import androidx.lifecycle.compose.LifecycleStartEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation3.ui.LocalNavAnimatedContentScope
import coil3.compose.AsyncImage
import coil3.compose.LocalPlatformContext
import com.meticulouscreations.homesafe.domain.model.cameraDisplayName
import com.meticulouscreations.homesafe.text.UiText
import com.meticulouscreations.homesafe.text.resolve
import com.meticulouscreations.homesafe.ui.VIDEO_ASPECT
import com.meticulouscreations.homesafe.ui.components.CameraStreamPlayer
import com.meticulouscreations.homesafe.ui.components.ImmersiveSystemBars
import com.meticulouscreations.homesafe.ui.components.KeepScreenOn
import com.meticulouscreations.homesafe.ui.components.LocalPictureInPicture
import com.meticulouscreations.homesafe.ui.components.MeasuredVideoShapes
import com.meticulouscreations.homesafe.ui.components.PictureInPicture
import com.meticulouscreations.homesafe.ui.components.PlayerRequest
import com.meticulouscreations.homesafe.ui.components.PulsingDot
import com.meticulouscreations.homesafe.ui.components.RecordingTimeline
import com.meticulouscreations.homesafe.ui.components.ShapedVideo
import com.meticulouscreations.homesafe.ui.components.TapEdge
import com.meticulouscreations.homesafe.ui.components.VideoSource
import com.meticulouscreations.homesafe.ui.components.cropAsZoomRest
import com.meticulouscreations.homesafe.ui.components.detectionStep
import com.meticulouscreations.homesafe.ui.components.eventThumbnailRequest
import com.meticulouscreations.homesafe.ui.components.isOnItsSide
import com.meticulouscreations.homesafe.ui.components.pictureInBox
import com.meticulouscreations.homesafe.ui.components.pinchZoomContent
import com.meticulouscreations.homesafe.ui.components.pinchZoomGestures
import com.meticulouscreations.homesafe.ui.components.rememberPictureInPicture
import com.meticulouscreations.homesafe.ui.components.rememberPinchZoomState
import com.meticulouscreations.homesafe.ui.components.turned
import com.meticulouscreations.homesafe.ui.components.zoomTapGestures
import com.meticulouscreations.homesafe.ui.fitVideo
import com.meticulouscreations.homesafe.ui.formatClockTime
import com.meticulouscreations.homesafe.ui.formatDuration
import com.meticulouscreations.homesafe.ui.isCompactLandscape
import com.meticulouscreations.homesafe.ui.showsTwoPanes
import com.meticulouscreations.homesafe.ui.theme.LocalFrigateExtraColors
import com.meticulouscreations.homesafe.ui.theme.segmentedCardShape
import com.meticulouscreations.homesafe.ui.windowHeight
import com.meticulouscreations.homesafe.ui.windowWidth
import com.meticulouscreations.homesafe.viewmodel.CameraDetailUiState
import com.meticulouscreations.homesafe.viewmodel.CameraDetailViewModel
import com.meticulouscreations.homesafe.viewmodel.LandedPersonViewModel
import com.meticulouscreations.homesafe.viewmodel.MomentCarTagViewModel
import com.meticulouscreations.homesafe.viewmodel.MomentItem
import com.meticulouscreations.homesafe.viewmodel.TimelineSpan
import dev.zacsweers.metrox.viewmodel.assistedMetroViewModel
import dev.zacsweers.metrox.viewmodel.metroViewModel
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.camera_behind_live
import homesafe.shared.generated.resources.camera_go_live
import homesafe.shared.generated.resources.camera_hide_controls
import homesafe.shared.generated.resources.camera_live
import homesafe.shared.generated.resources.camera_menu_detection_zones
import homesafe.shared.generated.resources.camera_menu_stats_hide
import homesafe.shared.generated.resources.camera_menu_stats_show
import homesafe.shared.generated.resources.camera_menu_tag_cars
import homesafe.shared.generated.resources.camera_moment_clip_length
import homesafe.shared.generated.resources.camera_next_detection
import homesafe.shared.generated.resources.camera_no_recordings
import homesafe.shared.generated.resources.camera_picture_in_picture
import homesafe.shared.generated.resources.camera_play
import homesafe.shared.generated.resources.camera_previous_detection
import homesafe.shared.generated.resources.camera_recent_activity
import homesafe.shared.generated.resources.camera_recent_empty
import homesafe.shared.generated.resources.camera_recent_loading
import homesafe.shared.generated.resources.camera_show_controls
import homesafe.shared.generated.resources.camera_skip_back
import homesafe.shared.generated.resources.camera_skip_forward
import homesafe.shared.generated.resources.camera_skip_seconds
import homesafe.shared.generated.resources.camera_timeline
import homesafe.shared.generated.resources.common_back
import homesafe.shared.generated.resources.common_dot_separator
import homesafe.shared.generated.resources.common_more_options
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull
import org.jetbrains.compose.resources.StringResource
import org.jetbrains.compose.resources.pluralStringResource
import org.jetbrains.compose.resources.stringResource
import kotlin.math.max
import kotlin.math.roundToInt

/**
 * [openAtEpochSeconds] is set when the screen was opened from a detection rather than from the
 * camera grid — the Moments tab's full-screen button — and the player starts at that instant in
 * the recording instead of live.
 *
 * [openedEventId] is that detection, when known. If its car is one the classifier didn't name,
 * the screen offers to tag it, and with [tagCarOnOpen] (a notification's "Tag car" button) opens
 * the picker straight away. If it's a person nobody named, the screen offers "Not a person".
 *
 * [visitCameras] are the cameras of the person's visit it was opened from, in order, when they
 * walked between linked cameras: chips under the player switch to the others at the instant on
 * screen, by [onSwitchCamera], which replaces this page rather than stacking another on it.
 *
 * [onClip] opens the clip editor around [anchorEpochSeconds] — the frame on screen, or "now" at
 * the live edge — with its splash landing at [originFraction] of the window (the scissors).
 *
 * Turn the phone on its side and the video takes the whole window: the header and the page under
 * the player go, the system bars hide, and the controls that were on the page — back, quality,
 * sound, clip, the timeline — come up over the picture on a tap and fade away again (see
 * [FullScreenPlayerChrome]). It is the same player in the same place in the composition, grown to
 * the window, so the stream never rebinds; turning back upright gives the page back as it was.
 *
 * A tablet on its side keeps the page, and has the room to lay it out across rather than down: the
 * video and its timeline at the start, and the prompts and recent activity beside them.
 *
 * On Android, leaving the app from here (Home, the recents) floats the video in the system's mini
 * player, picture-in-picture, as does the menu's "Picture-in-picture": the window shrinks to the
 * player, which is laid out full screen with none of its chrome (see [LocalPictureInPicture]).
 */
@OptIn(ExperimentalSharedTransitionApi::class, ExperimentalMaterial3ExpressiveApi::class)
@Composable
fun CameraDetailScreen(
    cameraName: String,
    warmStreamUrl: String?,
    warmPosterUrl: String?,
    sharedTransitionScope: SharedTransitionScope,
    onBack: () -> Unit,
    onEditDetectionZones: () -> Unit,
    onTagCars: () -> Unit = {},
    onClip: (anchorEpochSeconds: Double, originFraction: Offset) -> Unit = { _, _ -> },
    openAtEpochSeconds: Double? = null,
    openedEventId: String? = null,
    tagCarOnOpen: Boolean = false,
    visitCameras: List<String> = emptyList(),
    onSwitchCamera: (cameraName: String, atEpochSeconds: Double) -> Unit = { _, _ -> },
) {
    val viewModel = cameraDetailViewModel(cameraName)
    // The timeline's history is kept fresh only while this page is started: not in the
    // background, nor under the clip editor.
    LifecycleStartEffect(viewModel) {
        viewModel.setWatched(true)
        onStopOrDispose { viewModel.setWatched(false) }
    }
    val tagViewModel: MomentCarTagViewModel = metroViewModel()
    val tagState by tagViewModel.uiState.collectAsStateWithLifecycle()
    val personViewModel: LandedPersonViewModel = metroViewModel()
    val personState by personViewModel.uiState.collectAsStateWithLifecycle()
    // Deliberately *not* collected here: `viewModel.playback`, which changes four times a
    // second while a recording plays (position polls) and on every pixel of a timeline drag.
    // Each piece of UI that needs it collects it itself (PlayerSurface, QuickActionsRow,
    // TimelineSection), so those updates recompose three small scopes rather than this whole
    // screen — header, recent-activity cards and all.
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    val recentMoments by viewModel.recentMoments.collectAsStateWithLifecycle()
    val statsShown by viewModel.statsShown.collectAsStateWithLifecycle()
    val cameraAvailable = (uiState as? CameraDetailUiState.Found)?.streamUrl != null
    val hasQualityChoice = (uiState as? CameraDetailUiState.Found)?.let { it.gridStreamUrl != null && it.gridStreamUrl != it.streamUrl } ?: false
    val animatedVisibilityScope = LocalNavAnimatedContentScope.current
    val scrollState = rememberScrollState()
    val scope = rememberCoroutineScope()
    val fullScreen = isCompactLandscape()
    // Anything to watch can float: the card's stream until the view model's, then the camera's own.
    val pictureInPicture = rememberPictureInPicture(enabled = cameraAvailable || warmStreamUrl != null, aspectRatio = VIDEO_ASPECT)
    val onPictureInPicture = pictureInPicture.takeIf { it.available }?.let { it::enter }
    // Hidden from the moment this screen is the one arriving (or being returned to, from the clip
    // editor), and back as it starts to leave, so the camera list isn't revealed under hidden bars.
    if (fullScreen && animatedVisibilityScope.transition.targetState == EnterExitState.Visible) ImmersiveSystemBars()
    // The full-screen player fills the viewport from the top of the scroll, which is then held there.
    // The mini player is full screen too, but only for as long as it floats: the scroll the person
    // had is kept aside while it does (the shorter page would clamp it) and put back on growing.
    val inPictureInPicture = LocalPictureInPicture.current
    var scrollBeforePictureInPicture by remember { mutableIntStateOf(0) }
    var floated by remember { mutableStateOf(false) }
    LaunchedEffect(inPictureInPicture) {
        if (inPictureInPicture) {
            floated = true
            return@LaunchedEffect
        }
        if (floated) {
            floated = false
            if (!fullScreen) {
                withTimeoutOrNull(SCROLL_RESTORE_TIMEOUT_MS) {
                    snapshotFlow { scrollState.maxValue }.first { it >= scrollBeforePictureInPicture }
                }
                scrollState.scrollTo(scrollBeforePictureInPicture)
            }
        }
        snapshotFlow { scrollState.value }.collect { scrollBeforePictureInPicture = it }
    }
    LaunchedEffect(fullScreen) { if (fullScreen && !inPictureInPicture) scrollState.scrollTo(0) }
    // In a window much wider than a phone's (a tablet on its side, the desktop) a full-width 16:9
    // player would be the whole page. It stops growing at the width whose 16:9 is
    // PLAYER_MAX_HEIGHT_FRACTION of the window's height, and centres, so the timeline under it
    // is still in sight. On a phone held upright that width is wider than the phone.
    //
    // A tablet on its side (or a wide desktop window) has the width to put what the camera has
    // seen beside the video instead of under it: the video and its timeline down the start side,
    // the prompts and the recent activity in a column of their own at the end, each scrolling
    // on its own, so the timeline under the video is never pushed out of sight by the list.
    val besideVideo = !fullScreen && showsTwoPanes() && windowWidth() > windowHeight()
    val videoSideWidth = if (besideVideo) shellContentWidth() - CAMERA_SIDE_PANEL_WIDTH else shellContentWidth()
    val playerGutter = if (fullScreen) 0.dp else contentGutter(maxWidth = windowHeight() * PLAYER_MAX_HEIGHT_FRACTION * VIDEO_ASPECT, min = 0.dp, available = videoSideWidth)
    // How tall the scrolling area is — what the player grows into while zoomed. Held as state
    // rather than read here so that only the player's layout, not this screen, depends on it.
    val scrollViewportHeight = remember { mutableIntStateOf(0) }
    // 0 = the player is its 16:9 strip, 1 = it has taken over the viewport (see PlayerSurface).
    val zoomTakeover = remember { Animatable(0f) }

    // One line of feedback under the player's bar — what a tap did, or why it couldn't — that
    // clears itself. The words are kept separately so the fade-out still has something to fade.
    var hint by remember { mutableStateOf<QuickActionHint?>(null) }
    var hintText by remember { mutableStateOf<StringResource?>(null) }
    val showHint: (StringResource) -> Unit = { text ->
        hintText = text
        hint = QuickActionHint(text)
    }
    LaunchedEffect(hint) {
        if (hint != null) {
            delay(timeMillis = QUICK_ACTION_HINT_MS)
            hint = null
        }
    }

    // Arrived from a detection: seek to it once, on the way in. Keyed by the instant so a
    // recomposition doesn't yank the player back after the viewer has scrubbed away from it.
    LaunchedEffect(openAtEpochSeconds) {
        openAtEpochSeconds?.let(viewModel::playMoment)
    }
    LaunchedEffect(openedEventId) {
        openedEventId?.let {
            tagViewModel.lookUp(it, openPicker = tagCarOnOpen)
            personViewModel.lookUp(it)
        }
    }
    TagCarDialog(
        state = tagState,
        onTag = tagViewModel::tag,
        onNewCarDraftChange = tagViewModel::setNewCarDraft,
        onTagAsNewCar = tagViewModel::tagAsNewCar,
        onRetry = tagViewModel::retry,
        onDismiss = tagViewModel::dismiss,
    )

    // What the camera has seen and what it wants a word about: under the timeline on a phone, in
    // a column of its own beside the video on a tablet on its side.
    val activity: @Composable () -> Unit = {
        // The detection this screen was opened on, when its car went unrecognised.
        tagState.landed?.let { landed ->
            TagCarPrompt(summary = landed.summary, taggedAs = tagState.tagged[landed.eventId], onTag = tagViewModel::openLanded)
        }

        // ... or when its person was one nobody named: was anyone there?
        NotAPersonPrompt(state = personState, onMark = personViewModel::mark, onUndo = personViewModel::undo)

        // Cars in view that a classifier still wants a name for. Polls and recomposes on
        // its own, and takes no room when there's nothing to ask about.
        LiveLabelingSection(cameraName = cameraName)

        Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text(
                text = stringResource(Res.string.camera_recent_activity),
                style = MaterialTheme.typography.headlineSmallEmphasized,
                color = MaterialTheme.colorScheme.onSurface,
            )
            val moments = recentMoments
            if (moments.isNullOrEmpty()) {
                Text(
                    // Null is a question still out to the server, not an answer.
                    text = stringResource(if (moments == null) Res.string.camera_recent_loading else Res.string.camera_recent_empty),
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            } else {
                Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    moments.forEachIndexed { index, item ->
                        // Tapping a detection plays it in the player, from its start.
                        RecentMomentCard(
                            item = item,
                            shape = segmentedCardShape(index, moments.size),
                            onClick = {
                                viewModel.playMoment(item.event.startEpochSeconds)
                                scope.launch { scrollState.animateScrollTo(0) }
                            },
                            onTagCar = { tagViewModel.open(item.event) },
                        )
                    }
                }
            }
        }
    }

    Column(modifier = Modifier.fillMaxSize().background(if (fullScreen) Color.Black else MaterialTheme.colorScheme.background)) {
        // This header replaces the shell's top bar (the shell hides it while a nested screen is
        // up), so it steps in from the status bar itself. Full screen, the player's own chrome
        // carries the way back; the scrolling column below is the same one either way, so the
        // player in it stays put in the composition as the header comes and goes.
        if (!fullScreen) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .statusBarsPadding()
                    .padding(horizontal = 24.dp, vertical = nestedHeaderVerticalPadding()),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(onClick = onBack, shapes = IconButtonDefaults.shapes()) {
                    Icon(
                        imageVector = Icons.AutoMirrored.Filled.ArrowBack,
                        contentDescription = stringResource(Res.string.common_back),
                        tint = MaterialTheme.colorScheme.primary,
                    )
                }
                Text(
                    text = cameraDisplayName(cameraName),
                    style = MaterialTheme.typography.headlineMediumEmphasized,
                    color = MaterialTheme.colorScheme.onSurface,
                    maxLines = 1,
                    modifier = Modifier.weight(1f).padding(horizontal = 8.dp),
                    textAlign = TextAlign.Center,
                )
                CameraOverflowMenu(
                    onEditDetectionZones = onEditDetectionZones,
                    onTagCars = onTagCars,
                    statsShown = statsShown,
                    onToggleStats = viewModel::toggleStats,
                    onPictureInPicture = onPictureInPicture,
                )
            }
        }

        Row(modifier = Modifier.weight(1f)) {
            Column(
                modifier = Modifier
                    .weight(1f)
                    .onSizeChanged { scrollViewportHeight.intValue = it.height }
                    .verticalScroll(scrollState, enabled = !fullScreen),
            ) {
                PlayerSurface(
                    cameraAvailable = cameraAvailable,
                    cameraName = cameraName,
                    playerKey = cameraName,
                    warmStreamUrl = warmStreamUrl,
                    warmPosterUrl = warmPosterUrl,
                    viewportHeight = scrollViewportHeight,
                    // The scroll runs under the floating nav bar; the zoomed video is centred above it.
                    bottomInsetPx = with(LocalDensity.current) { bottomNavClearance().roundToPx() },
                    takeover = zoomTakeover,
                    // The zoomed player fills the viewport only from the top of the scroll.
                    onZoomStarted = { scope.launch { scrollState.animateScrollTo(0) } },
                    fullScreen = fullScreen,
                    pictureInPicture = pictureInPicture,
                    hasQualityChoice = hasQualityChoice,
                    hint = hintText.takeIf { hint != null },
                    showHint = showHint,
                    onBack = onBack,
                    onClip = { origin -> onClip(viewModel.clipAnchorEpochSeconds(), origin) },
                    // The header's own menu, in white, at the end of the chrome's top row.
                    overflowMenu = { onOpenChange ->
                        CameraOverflowMenu(
                            onEditDetectionZones = onEditDetectionZones,
                            onTagCars = onTagCars,
                            statsShown = statsShown,
                            onToggleStats = viewModel::toggleStats,
                            onPictureInPicture = onPictureInPicture,
                            tint = Color.White,
                            onOpenChange = onOpenChange,
                        )
                    },
                    modifier = with(sharedTransitionScope) {
                        // The video is the one thing that moves between here and the card (this
                        // screen only fades — see SharedElementPush / SharedElementPop); its corners
                        // round off on the way to the card and square up on the way here.
                        Modifier.padding(horizontal = playerGutter).sharedBounds(
                            sharedContentState = rememberSharedContentState(key = cameraVideoSharedKey(cameraName)),
                            animatedVisibilityScope = animatedVisibilityScope,
                            boundsTransform = CameraVideoBoundsTransform,
                            clipInOverlayDuringTransition = rememberCameraVideoOverlayClip(
                                animatedVisibilityScope = animatedVisibilityScope,
                                visibleRadius = 0.dp,
                                hiddenRadius = CAMERA_CARD_CORNER_RADIUS,
                            ),
                        )
                    },
                )

                // Full screen there is no page: the player is the viewport, and what the page offered
                // is on the player's chrome.
                if (fullScreen) return@Column

                // The player's own bar, under the picture and as wide as it: zoomed, the player
                // pushes it down out of the viewport along with the rest of the page.
                QuickActionsRow(
                    cameraName = cameraName,
                    cameraAvailable = cameraAvailable,
                    hasQualityChoice = hasQualityChoice,
                    showHint = showHint,
                    onClip = { origin -> onClip(viewModel.clipAnchorEpochSeconds(), origin) },
                    modifier = Modifier.padding(horizontal = playerGutter),
                )

                Column(
                    modifier = Modifier
                        // Beside the activity column the timeline lines up with the video's edges.
                        .padding(horizontal = if (besideVideo) TAB_CONTENT_HORIZONTAL_PADDING else contentGutter())
                        .padding(top = 16.dp, bottom = bottomNavClearance()),
                    verticalArrangement = Arrangement.spacedBy(24.dp),
                ) {
                    AnimatedVisibility(visible = hint != null) {
                        Text(
                            text = hintText?.let { stringResource(it) }.orEmpty(),
                            style = MaterialTheme.typography.labelMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            textAlign = TextAlign.Center,
                            modifier = Modifier.fillMaxWidth(),
                        )
                    }

                    // First on the page, straight under the video it drives, and there whatever else
                    // the page has to say: the prompts and the cars in view below come and go, and
                    // would move it out from under a thumb each time they did.
                    // Opened from a person's visit across linked cameras: the same instant on the others.
                    // Known from the route, so it is there from the start and never moves the timeline.
                    AlsoSeenOn(
                        cameraName = cameraName,
                        visitCameras = visitCameras,
                        onSwitch = { camera -> onSwitchCamera(camera, viewModel.clipAnchorEpochSeconds()) },
                    )

                    TimelineSection(cameraName = cameraName)

                    if (!besideVideo) activity()
                }
            }

            if (besideVideo) {
                Column(
                    modifier = Modifier
                        .width(CAMERA_SIDE_PANEL_WIDTH)
                        .fillMaxHeight()
                        .verticalScroll(rememberScrollState())
                        .padding(horizontal = TAB_CONTENT_HORIZONTAL_PADDING).padding(top = 8.dp, bottom = bottomNavClearance()),
                    verticalArrangement = Arrangement.spacedBy(24.dp),
                ) {
                    activity()
                }
            }
        }
    }
}

/** The column beside the video on a tablet on its side: the width of a phone's page, for the same cards. */
private val CAMERA_SIDE_PANEL_WIDTH = 400.dp

/**
 * This screen's view model, resolved from the graph rather than passed down as a parameter.
 *
 * `viewModel()` returns whatever is already in the nav entry's [ViewModelStore] for [key], and
 * only calls the factory when nothing is there — so every composable on this screen that asks
 * for it gets the *same* instance and the camera is polled once, not once per caller. That
 * holds only while they share a ViewModelStoreOwner (they are all inside one nav destination)
 * and pass the same key, which is why the key lives here and not at each call site.
 */
@Composable
internal fun cameraDetailViewModel(cameraName: String): CameraDetailViewModel =
    assistedMetroViewModel<CameraDetailViewModel, CameraDetailViewModel.Factory>(key = cameraName) {
        create(cameraName)
    }

/**
 * The video, plus its overlays: play/pause, buffering, and the "stats for nerds" panel when the
 * menu has asked for it ([PlayerStreamStats]).
 *
 * At rest this is a 16:9 strip at the top of the scroll, with the player's bar ([QuickActionsRow]:
 * the LIVE pill, the time, quality, sound, clip) under it rather than over the picture.
 * A double tap on its left or right third steps the recording [SKIP_SECONDS] back or forward, as
 * on any video player, and says so over that side ([SkipBadge]); further taps there while that is
 * up keep stepping. The middle third is the zoom's.
 * Zooming in — a pinch, a double tap, or a finger held on the picture, as on a Home card — takes
 * over the whole scroll viewport ([viewportHeight]): the surface grows downward
 * until it fills the screen, pushing the rest of the page out of view, and the video sits centred
 * in the part above the floating nav bar ([bottomInsetPx]), so the enlarged picture has the full
 * height of a portrait screen to spread into rather than being clipped to its own strip. Zooming
 * back out gives the space back.
 *
 * [fullScreen] — the phone on its side — is that same takeover held open, with nothing under it
 * to keep clear of: the surface is the viewport, black to its edges, and the picture is the
 * largest 16:9 that fits (a phone's screen is wider than that, so it stands between two black
 * bars until it is pinched larger). A tap then shows or hides the chrome ([FullScreenPlayerChrome])
 * rather than pausing, as every full-screen player does; pause is a button on the chrome. The
 * chrome stands in for the page the player has covered, so it is handed what the page's quick
 * actions were: [hasQualityChoice], the line of feedback they report into ([hint], null when there
 * is nothing to say; [showHint] to say it), the ways out — [onBack], and [onClip] into the editor —
 * and the header's [overflowMenu], which tells the chrome when it is open.
 *
 * In the mini player ([LocalPictureInPicture]) it is full screen with nothing over the picture
 * but the spinner: the window is too small for the chrome, and takes no touches to bring it up.
 * [pictureInPicture] is told where the picture's box is, for the mini player to grow from.
 */
@OptIn(ExperimentalMaterial3ExpressiveApi::class)
@Composable
private fun PlayerSurface(
    cameraAvailable: Boolean,
    cameraName: String,
    playerKey: String,
    warmStreamUrl: String?,
    warmPosterUrl: String?,
    viewportHeight: IntState,
    bottomInsetPx: Int,
    takeover: Animatable<Float, *>,
    onZoomStarted: () -> Unit,
    fullScreen: Boolean,
    pictureInPicture: PictureInPicture,
    hasQualityChoice: Boolean,
    hint: StringResource?,
    showHint: (StringResource) -> Unit,
    onBack: () -> Unit,
    onClip: (originFraction: Offset) -> Unit,
    overflowMenu: @Composable (onOpenChange: (Boolean) -> Unit) -> Unit,
    modifier: Modifier = Modifier,
) {
    val viewModel = cameraDetailViewModel(cameraName)
    val inPictureInPicture = LocalPictureInPicture.current
    val playback by viewModel.playback.collectAsStateWithLifecycle()
    val statsShown by viewModel.statsShown.collectAsStateWithLifecycle()
    val turnDegrees by viewModel.turnDegrees.collectAsStateWithLifecycle()
    val crop by viewModel.crop.collectAsStateWithLifecycle()
    val videoFit by viewModel.videoFit.collectAsStateWithLifecycle()
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    // The live stream the picture's shape is known by (see MeasuredVideoShapes), recordings and
    // all: only a Nest camera's ([videoFit]) is measured, and its recordings are the same picture.
    val shapeUrl = (uiState as? CameraDetailUiState.Found)?.streamUrl ?: warmStreamUrl
    val request = playback.playerRequest
    // Someone watching a camera isn't touching the screen: it stays lit while the video plays
    // (live or recorded, the card's stream included until the view model's arrives), and may
    // sleep again once it's paused.
    if (playback.isPlaying && (request != null || warmStreamUrl != null)) KeepScreenOn()
    val zoom = rememberPinchZoomState()
    // The crop the camera was framed with is where the zoom rests, rather than a cut of the
    // picture: the page opens on the same view, and a pinch can pan past the crop's edges, as far
    // as the picture's own, or close out to the whole picture. Its shape is read here, so it rests
    // anew once it is known.
    val pictureAspect = shapeUrl?.let { MeasuredVideoShapes[it] }
    val onItsSide = isOnItsSide(turnDegrees)
    val zoomRest = remember(crop, pictureAspect, videoFit, onItsSide) {
        cropAsZoomRest(crop, boxAspect = VIDEO_ASPECT, aspect = pictureAspect, fit = videoFit, onItsSide = onItsSide)
    }
    val picture = remember(pictureAspect, videoFit, onItsSide) {
        pictureInBox(boxAspect = VIDEO_ASPECT, aspect = pictureAspect, fit = videoFit, onItsSide = onItsSide)
    }
    SideEffect { zoom.restOn(zoomRest, picture) }
    val haptic = LocalHapticFeedback.current
    // Read by the tap handler, which must not restart on a rotation.
    val isFullScreen by rememberUpdatedState(fullScreen)

    // The chrome is up on arrival, so the way back is in sight, and goes after a few seconds of
    // being left alone — but not while paused (the picture isn't going anywhere), mid-scrub,
    // with one of its menus open ([chromeHeld]), or while the keyboard's focus is on one of its
    // controls ([chromeFocused]). [chromeTouched] restarts the wait: each use of a control bumps it.
    var chromeShown by remember { mutableStateOf(true) }
    var chromeHeld by remember { mutableStateOf(false) }
    var chromeFocused by remember { mutableStateOf(false) }
    var chromeTouched by remember { mutableIntStateOf(0) }
    // Remembered: the gesture node is keyed on them, and must not restart under a finger.
    val onTap = remember(viewModel) { { if (isFullScreen) chromeShown = !chromeShown else viewModel.togglePlayPause() } }
    // The same tick a held Home card gives as its video lifts out.
    val onHoldZoom = remember(haptic) { { haptic.performHapticFeedback(HapticFeedbackType.LongPress) } }
    // What the taps on one side of the video have stepped, while the badge saying so is up.
    var skip by remember { mutableStateOf<SkipFeedback?>(null) }
    LaunchedEffect(skip) {
        if (skip != null) {
            delay(timeMillis = SKIP_BADGE_MS)
            skip = null
        }
    }
    val skipToward = remember(viewModel) {
        { edge: TapEdge ->
            val seconds = if (edge == TapEdge.Left) -SKIP_SECONDS else SKIP_SECONDS
            // Nowhere to go (forward at the live edge, or nothing recorded) says nothing.
            if (viewModel.skipBy(seconds.toDouble())) {
                skip = SkipFeedback(edge, seconds = (skip?.takeIf { it.edge == edge }?.seconds ?: 0) + SKIP_SECONDS)
            }
        }
    }
    val onEdgeTap = remember(skipToward) {
        { edge: TapEdge, taps: Int ->
            // A double tap steps. A single one is a step too while the badge from the last is
            // still up on its side, so tapping on keeps going; otherwise it is an ordinary tap.
            val steps = taps >= 2 || skip?.edge == edge
            if (steps) skipToward(edge)
            steps
        }
    }
    // The chrome reports its menus and its focus while it is composed, and it can leave with
    // either still set — turned upright with a menu open, hidden by a tap. Whenever it goes,
    // or comes back afresh, nothing is holding it.
    LaunchedEffect(fullScreen, chromeShown) {
        if (!fullScreen || !chromeShown) {
            chromeHeld = false
            chromeFocused = false
        }
    }
    LaunchedEffect(fullScreen) { if (fullScreen) chromeShown = true }
    val scrubbing = playback.scrubEpochSeconds != null
    // How long "left alone" is belongs to the person: someone using a screen reader or a switch
    // has told the system how long controls that disappear should wait for them.
    val accessibilityManager = LocalAccessibilityManager.current
    LaunchedEffect(fullScreen, chromeShown, chromeHeld, chromeFocused, chromeTouched, playback.isPlaying, scrubbing) {
        if (fullScreen && chromeShown && !chromeHeld && !chromeFocused && playback.isPlaying && !scrubbing) {
            val wait = accessibilityManager?.calculateRecommendedTimeoutMillis(
                originalTimeoutMillis = FULL_SCREEN_CHROME_MS,
                containsIcons = true,
                containsText = true,
                containsControls = true,
            ) ?: FULL_SCREEN_CHROME_MS
            delay(timeMillis = wait)
            chromeShown = false
        }
    }
    val takeoverFraction: () -> Float = if (fullScreen) ({ 1f }) else ({ takeover.value })

    // [takeover]: 0 = the 16:9 strip, 1 = the full viewport. Driven from a snapshotFlow so the
    // pinch's per-frame scale changes never recompose this surface; only the zoomed flip does.
    LaunchedEffect(zoom) {
        snapshotFlow { zoom.isZoomed }.collectLatest { zoomed ->
            if (zoomed) onZoomStarted()
            takeover.animateTo(if (zoomed) 1f else 0f, tween(ZOOM_TAKEOVER_MS))
        }
    }

    // Two boxes grow together: the outer one is the backdrop and runs the full viewport, under
    // the nav bar, so nothing below shows through; the inner one is the zoom viewport — what
    // receives the pinch, clips the picture and centres it — and stops above the nav bar.
    Box(
        modifier = modifier
            .fillMaxWidth()
            .zoomTakeoverHeight(takeover = takeoverFraction, viewportHeight = viewportHeight, fillViewport = fullScreen)
            .background(if (fullScreen) Color.Black else MaterialTheme.colorScheme.surfaceContainerLowest),
    ) {
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .zoomTakeoverHeight(
                    takeover = takeoverFraction,
                    viewportHeight = viewportHeight,
                    bottomInsetPx = if (fullScreen) 0 else bottomInsetPx,
                    fillViewport = fullScreen,
                )
                .clipToBounds()
                .pinchZoomGestures(zoom),
        ) {
            // The video and its scrub preview zoom together; the pills and buttons over them don't.
            // The video keeps its 16:9 shape (both players stretch to fill) and stays centred, as
            // large as the surface allows: letterboxed while the surface is taller than that, and
            // pillarboxed where it is wider (full screen on a phone), until zoomed past either.
            Box(
                modifier = Modifier
                    .fitVideo()
                    .align(Alignment.Center)
                    // The box at rest, before the zoom scales what is in it.
                    .then(pictureInPicture.sourceModifier)
                    .pinchZoomContent(zoom),
            ) {
                // Until the view model has chosen a stream (its first camera read is still in
                // flight), keep showing what the card was playing, on the same pooled player; the
                // view model's first request is that very stream, so nothing reloads. One call site
                // for both, so the surface bound as the transition starts is the one that stays:
                // swapping call sites mid-transition bound a second, empty surface, and the video
                // went blank just as the card finished flying in.
                val warmRequest = remember(warmStreamUrl, warmPosterUrl) {
                    warmStreamUrl?.let { PlayerRequest(VideoSource.Live(it, warmPosterUrl)) }
                }
                val shownRequest = request ?: warmRequest
                if (shownRequest != null) {
                    // Framed the way the camera was in Arrange mode: turned (on its side, it fits the
                    // 16:9 box at the inverse shape, see ShapedVideo), recordings as well as live,
                    // and cropped by the zoom's rest (above) rather than here, so all of it is there to zoom out to:
                    // unclipped, so a picture filling the box past its edges keeps them, for the viewport to clip.
                    // A Nest camera's picture shows at its own shape ([videoFit]); every other camera's is stretched to the box.
                    ShapedVideo(streamUrl = shapeUrl, fit = videoFit, modifier = Modifier.fillMaxSize(), turnDegrees = turnDegrees, clip = false) { pictureModifier, measure ->
                        // Same playerKey as the grid card: this binds to the player the card was already
                        // running, so live video is on screen before the shared-element transition ends.
                        CameraStreamPlayer(
                            request = shownRequest,
                            modifier = pictureModifier,
                            playerKey = playerKey,
                            onPositionChanged = viewModel::onPlayerPositionChanged,
                            onBufferingChanged = viewModel::onBufferingChanged,
                            onStreamStatusChanged = viewModel::onStreamStatusChanged,
                            onPlaybackEnded = viewModel::onPlaybackEnded,
                            onPlaybackError = viewModel::onPlaybackError,
                            onAudioAvailabilityChanged = viewModel::onAudioAvailabilityChanged,
                            // The player measures the stream only while the panel is up to show it, or
                            // while ShapedVideo still needs the picture's shape.
                            onStreamStats = when {
                                measure != null && statsShown -> { stats ->
                                    measure(stats)
                                    viewModel.onStreamStats(stats)
                                }

                                measure != null -> measure

                                statsShown -> viewModel::onStreamStats

                                else -> null
                            },
                            turnDegrees = turnDegrees,
                        )
                    }
                } else {
                    Icon(
                        imageVector = Icons.Filled.VideocamOff,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.3f),
                        modifier = Modifier.align(Alignment.Center).size(56.dp),
                    )
                }

                // While the finger is on the timeline, or the player is on its way to a seek target, a
                // real frame of that moment sits over the video — YouTube-style scrub previews, and no
                // pre-seek frame lingering while the new position buffers.
                val previewEpoch = playback.scrubEpochSeconds ?: playback.seekPreviewEpochSeconds
                if (previewEpoch != null) {
                    ShapedVideo(streamUrl = shapeUrl, fit = videoFit, modifier = Modifier.fillMaxSize(), turnDegrees = turnDegrees, clip = false) { pictureModifier, _ ->
                        Box(modifier = pictureModifier.clipToBounds()) {
                            SeekPreview(epochSeconds = previewEpoch, snapshotUrlFor = viewModel::recordingSnapshotUrl, modifier = Modifier.fillMaxSize().turned(turnDegrees))
                        }
                    }
                }
            }

            // Full screen the tap is for the chrome, so it is there to take even with no stream.
            if (request != null || fullScreen) {
                // Once the chrome has faded this layer is the only way to it, so full screen it is
                // a button in its own right: named for a screen reader, which can activate it, and
                // focusable, so Enter or Space on a keyboard does what a tap does. The pointer
                // input stays as it was — a clickable would swallow the double tap and the hold
                // that zoom.
                val toggleChromeLabel = stringResource(if (chromeShown) Res.string.camera_hide_controls else Res.string.camera_show_controls)
                val skipBackLabel = pluralStringResource(Res.plurals.camera_skip_back, SKIP_SECONDS, SKIP_SECONDS)
                val skipForwardLabel = pluralStringResource(Res.plurals.camera_skip_forward, SKIP_SECONDS, SKIP_SECONDS)
                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .testTag(PLAYER_TAPS_TEST_TAG)
                        .then(
                            if (fullScreen) {
                                Modifier
                                    .semantics {
                                        role = Role.Button
                                        onClick(label = toggleChromeLabel) {
                                            chromeShown = !chromeShown
                                            true
                                        }
                                        // The double taps on the sides, for someone who has none to give.
                                        customActions = listOf(
                                            CustomAccessibilityAction(skipBackLabel) {
                                                skipToward(TapEdge.Left)
                                                true
                                            },
                                            CustomAccessibilityAction(skipForwardLabel) {
                                                skipToward(TapEdge.Right)
                                                true
                                            },
                                        )
                                    }
                                    .onKeyEvent { event ->
                                        val activates = event.type == KeyEventType.KeyUp && event.key in ACTIVATION_KEYS
                                        if (activates) chromeShown = !chromeShown
                                        activates
                                    }
                                    .focusable()
                            } else {
                                Modifier
                            },
                        )
                        .zoomTapGestures(zoom, onTap = onTap, onHoldZoom = onHoldZoom, onEdgeTap = onEdgeTap),
                )
            }

            SkipBadge(skip = skip, modifier = Modifier.matchParentSize())

            // A paused player can sit buffering (a live HLS stream paused before its first
            // segments came): that is not waiting for anything, and the play button must show.
            val waiting = playback.isLoadingPlaylist || (playback.isBuffering && playback.isPlaying)
            when {
                // Only whether it is still coming fits in the mini player.
                inPictureInPicture && !waiting -> Unit

                waiting -> ContainedLoadingIndicator(
                    modifier = Modifier.align(Alignment.Center),
                    containerColor = MaterialTheme.colorScheme.surfaceContainerHigh.copy(alpha = 0.88f),
                    indicatorColor = MaterialTheme.colorScheme.primary,
                )

                // The chrome has a play button of its own in this very spot, and that one works.
                fullScreen && chromeShown -> Unit

                request != null && !playback.isPlaying -> Box(
                    modifier = Modifier
                        .align(Alignment.Center)
                        .size(64.dp)
                        .background(MaterialTheme.colorScheme.surfaceContainerHigh.copy(alpha = 0.9f), CircleShape),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = Icons.Filled.PlayArrow,
                        contentDescription = stringResource(Res.string.camera_play),
                        tint = MaterialTheme.colorScheme.onSurface,
                        modifier = Modifier.size(36.dp),
                    )
                }
            }

            if (fullScreen) {
                // matchParentSize, not fillMaxSize: AnimatedVisibility measures to its content.
                AnimatedVisibility(
                    visible = chromeShown && !inPictureInPicture,
                    modifier = Modifier.matchParentSize(),
                    enter = fadeIn(tween(FULL_SCREEN_CHROME_FADE_MS)),
                    exit = fadeOut(tween(FULL_SCREEN_CHROME_FADE_MS)),
                ) {
                    FullScreenPlayerChrome(
                        cameraName = cameraName,
                        cameraAvailable = cameraAvailable,
                        hasQualityChoice = hasQualityChoice,
                        hint = hint,
                        showHint = showHint,
                        onBack = onBack,
                        onClip = onClip,
                        onTouch = { chromeTouched++ },
                        onHold = { chromeHeld = it },
                        onFocusChange = { chromeFocused = it },
                        overflowMenu = overflowMenu,
                    )
                }
                // Over the chrome, so its close button is always there to press, and down the
                // side, between the chrome's top row and its timeline.
                if (!inPictureInPicture) {
                    PlayerStreamStats(
                        cameraName = cameraName,
                        modifier = Modifier
                            .align(Alignment.CenterStart)
                            .windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Horizontal))
                            .padding(start = 16.dp),
                    )
                }
                return@Box
            }

            // On the page the LIVE pill and the time are on the bar under the picture
            // (QuickActionsRow), so nothing else sits over the video but this, when asked for.
            PlayerStreamStats(
                cameraName = cameraName,
                modifier = Modifier.align(Alignment.TopEnd).padding(start = 12.dp, top = 12.dp, end = 12.dp),
            )
        }
    }
}

/**
 * The recording frame for [epochSeconds], debounced so a drag asks Frigate for a frame only once
 * the finger has paused for a beat (each frame is an ffmpeg extraction server-side), and layered
 * over the previous frame so a still-loading one never flashes the video through.
 */
@Composable
private fun SeekPreview(epochSeconds: Double, snapshotUrlFor: (Double) -> String?, modifier: Modifier = Modifier) {
    var settledUrl by remember { mutableStateOf<String?>(null) }
    var shownUrl by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(epochSeconds) {
        // The first moment shows immediately (a tap, or the seek target); only successive drag
        // positions wait for the finger to pause.
        if (settledUrl != null) delay(SCRUB_PREVIEW_DEBOUNCE_MS)
        settledUrl = snapshotUrlFor(epochSeconds)
    }
    // FillBounds, like the video underneath (see CameraStreamPlayer), so the preview lands exactly over it.
    Box(modifier) {
        shownUrl?.let {
            AsyncImage(model = it, contentDescription = null, contentScale = ContentScale.FillBounds, modifier = Modifier.fillMaxSize())
        }
        settledUrl?.let { url ->
            AsyncImage(
                model = url,
                contentDescription = null,
                contentScale = ContentScale.FillBounds,
                modifier = Modifier.fillMaxSize(),
                onSuccess = { shownUrl = url },
            )
        }
    }
}

/**
 * What the taps on a side of the video have done, said over that side: which way, and how many
 * seconds in all. It fades in on the first step, counts up with each further one, and goes once
 * the tapping stops. It takes no touches, so the taps that keep it going land on the video under it.
 */
@OptIn(ExperimentalMaterial3ExpressiveApi::class)
@Composable
private fun SkipBadge(skip: SkipFeedback?, modifier: Modifier = Modifier) {
    // The badge outlasts the step by the length of its fade.
    var lastSkip by remember { mutableStateOf(skip) }
    if (skip != null) lastSkip = skip
    val spatial = MaterialTheme.motionScheme.fastSpatialSpec<Float>()
    val effects = MaterialTheme.motionScheme.fastEffectsSpec<Float>()
    AnimatedVisibility(
        visible = skip != null,
        modifier = modifier,
        enter = fadeIn(effects) + scaleIn(spatial, initialScale = 0.85f),
        exit = fadeOut(effects) + scaleOut(spatial, targetScale = 0.9f),
    ) {
        val shown = lastSkip ?: return@AnimatedVisibility
        val back = shown.edge == TapEdge.Left
        Box(modifier = Modifier.fillMaxSize()) {
            // Centred in the third that was tapped. Left and right as on the glass, like the taps.
            Box(
                modifier = Modifier
                    .align(if (back) AbsoluteAlignment.CenterLeft else AbsoluteAlignment.CenterRight)
                    .fillMaxWidth(SKIP_BADGE_WIDTH_FRACTION),
                contentAlignment = Alignment.Center,
            ) {
                Column(
                    modifier = Modifier
                        .clip(RoundedCornerShape(16.dp))
                        .background(LocalFrigateExtraColors.current.glassFill)
                        .padding(horizontal = 12.dp, vertical = 8.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(2.dp),
                ) {
                    Icon(
                        imageVector = if (back) Icons.Filled.FastRewind else Icons.Filled.FastForward,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.onSurface,
                        modifier = Modifier.size(24.dp),
                    )
                    Text(
                        text = pluralStringResource(Res.plurals.camera_skip_seconds, shown.seconds, shown.seconds),
                        style = MaterialTheme.typography.labelMedium,
                        color = MaterialTheme.colorScheme.onSurface,
                        maxLines = 1,
                        // Said aloud as well: a step taken through a screen reader's action shows nowhere else.
                        modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
                    )
                }
            }
        }
    }
}

/** The layer over the video that takes its taps, for tests: a tap, a double tap on a side, a hold. */
const val PLAYER_TAPS_TEST_TAG = "camera_player_taps"

/** A fresh instance per step (identity equality), so each one restarts the badge's wait. */
private class SkipFeedback(val edge: TapEdge, val seconds: Int)

/** How far a double tap on a side of the video steps. */
private const val SKIP_SECONDS = 10

/** How long to wait for the page to be tall enough again after the mini player before restoring the scroll as far as it goes. */
private const val SCROLL_RESTORE_TIMEOUT_MS = 1_000L

/** How long the badge stays after the last step: long enough for the next tap of a run to find it up. */
private const val SKIP_BADGE_MS = 900L

/** The badge's side of the video is the third the taps land in. */
private const val SKIP_BADGE_WIDTH_FRACTION = 1f / 3f

private const val SCRUB_PREVIEW_DEBOUNCE_MS = 150L

private const val QUICK_ACTION_HINT_MS = 3_000L
internal const val ZOOM_TAKEOVER_MS = 300

/** How long the full-screen player's chrome stays up once it has been left alone. */
private const val FULL_SCREEN_CHROME_MS = 4_000L
private const val FULL_SCREEN_CHROME_FADE_MS = 180

/** The most of the window's height the player takes while the page is under it. */
private const val PLAYER_MAX_HEIGHT_FRACTION = 0.6f

/** The keys that press a focused button: what Enter, Space or a D-pad's centre does on any other one. */
private val ACTIVATION_KEYS = setOf(Key.Enter, Key.NumPadEnter, Key.Spacebar, Key.DirectionCenter)

/**
 * Sizes the player surface between its 16:9 strip ([takeover] = 0) and the scroll viewport's
 * height less [bottomInsetPx] ([takeover] = 1) — see [playerSurfaceHeight]. Both inputs are read
 * during layout, so the takeover animation and a viewport resize re-measure this node without
 * recomposing anything. [fillViewport] is the full-screen player: the viewport's height exactly.
 */
private fun Modifier.zoomTakeoverHeight(
    takeover: () -> Float,
    viewportHeight: IntState,
    bottomInsetPx: Int = 0,
    fillViewport: Boolean = false,
): Modifier = layout { measurable, constraints ->
    val width = constraints.maxWidth
    val height = playerSurfaceHeight(width, viewportHeight.intValue, bottomInsetPx, takeover(), fillViewport)
    val placeable = measurable.measure(Constraints.fixed(width, height))
    layout(width, height) { placeable.place(0, 0) }
}

/**
 * How tall the player's surface is, [width] across, in a scroll viewport [viewportHeight] tall.
 *
 * On the page it runs from its 16:9 strip ([takeover] 0) to the viewport less [bottomInsetPx]
 * ([takeover] 1, pinched larger), and is never shorter than the strip: a page scrolls, so a
 * strip taller than what is left of the viewport is simply scrolled.
 *
 * [fillViewport] — full screen, the phone on its side — is the viewport and nothing else. That
 * window is wider than 16:9, so the strip would be *taller* than the viewport, and nothing
 * scrolls there: a surface the strip's height hangs off the foot of the window, taking the
 * bottom of the picture and the timeline with it. (Before the viewport has been measured, on the
 * first frame, there is only the strip to go by.)
 */
internal fun playerSurfaceHeight(width: Int, viewportHeight: Int, bottomInsetPx: Int, takeover: Float, fillViewport: Boolean): Int {
    val strip = (width / VIDEO_ASPECT).roundToInt()
    if (fillViewport && viewportHeight > 0) return viewportHeight
    val expanded = max(strip, viewportHeight - bottomInsetPx)
    return lerp(strip, expanded, takeover)
}

/** A fresh instance per tap (identity equality), so repeating the same words restarts the auto-clear. */
private class QuickActionHint(val text: StringResource)

/** Red and pulsing at the live edge; tonal Expressive pill (and a button back to live) while watching history. */
@OptIn(ExperimentalMaterial3ExpressiveApi::class)
@Composable
internal fun LivePill(isLive: Boolean, onClick: () -> Unit, modifier: Modifier = Modifier) {
    val container = if (isLive) MaterialTheme.colorScheme.errorContainer.copy(alpha = 0.9f) else MaterialTheme.colorScheme.surfaceContainerHigh
    val content = if (isLive) MaterialTheme.colorScheme.onErrorContainer else MaterialTheme.colorScheme.onSurface
    val dotColor = if (isLive) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.outline
    Row(
        modifier = modifier
            .clip(CircleShape)
            .background(container, CircleShape)
            .clickable(enabled = !isLive, onClick = onClick)
            .padding(horizontal = 12.dp, vertical = 6.dp),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (isLive) {
            PulsingDot(color = dotColor, size = 8.dp)
        } else {
            Box(modifier = Modifier.size(8.dp).background(dotColor, CircleShape))
        }
        Text(
            text = stringResource(if (isLive) Res.string.camera_live else Res.string.camera_go_live),
            style = MaterialTheme.typography.labelSmallEmphasized,
            color = content,
        )
    }
}

/**
 * The time on screen and how far behind live it is. [onVideo] puts it in a line on a glass backing,
 * to read over the picture; on the player's bar under the picture it needs no backing and stacks.
 */
@Composable
internal fun BehindLiveReadout(playheadEpochSeconds: Double, cameraName: String, modifier: Modifier = Modifier, onVideo: Boolean = true) {
    val viewModel = cameraDetailViewModel(cameraName)
    val now by viewModel.nowEpochSeconds.collectAsStateWithLifecycle()
    BehindLiveReadout(playheadEpochSeconds = playheadEpochSeconds, nowEpochSeconds = now, modifier = modifier, onVideo = onVideo)
}

/** The readout itself, given the time now. */
@Composable
internal fun BehindLiveReadout(playheadEpochSeconds: Double, nowEpochSeconds: Double, modifier: Modifier = Modifier, onVideo: Boolean = true) {
    val clock: @Composable () -> Unit = {
        Text(
            text = formatClockTime(playheadEpochSeconds, withSeconds = true),
            style = MaterialTheme.typography.labelMedium,
            color = MaterialTheme.colorScheme.onSurface,
            maxLines = 1,
        )
    }
    val behind: @Composable () -> Unit = {
        Text(
            text = stringResource(Res.string.camera_behind_live, formatDuration(nowEpochSeconds - playheadEpochSeconds)),
            style = if (onVideo) MaterialTheme.typography.labelMedium else MaterialTheme.typography.labelSmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            maxLines = 1,
        )
    }
    if (onVideo) {
        Row(
            modifier = modifier
                .clip(RoundedCornerShape(8.dp))
                .background(LocalFrigateExtraColors.current.glassFill)
                .padding(horizontal = 10.dp, vertical = 4.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            clock()
            behind()
        }
    } else {
        // The bar shares its width with the GO LIVE pill and three buttons: one over the other.
        Column(modifier = modifier) {
            clock()
            behind()
        }
    }
}

/**
 * The camera's timeline and the chips that choose how much of it to show.
 *
 * On the page it is headed "Timeline". [overVideo] is the full-screen player's: the heading gives
 * its place to the "behind live" readout (which on the page sits on the bar under the player), and
 * [onTouch] reports each use of it, so the chrome it is part of stays up while it is in use.
 */
@OptIn(ExperimentalMaterial3ExpressiveApi::class)
@Composable
internal fun TimelineSection(cameraName: String, modifier: Modifier = Modifier, overVideo: Boolean = false, onTouch: () -> Unit = {}) {
    val viewModel = cameraDetailViewModel(cameraName)
    val playback by viewModel.playback.collectAsStateWithLifecycle()
    val now by viewModel.nowEpochSeconds.collectAsStateWithLifecycle()
    val detections by viewModel.timelineDetections.collectAsStateWithLifecycle()

    Column(modifier = modifier, verticalArrangement = Arrangement.spacedBy(if (overVideo) 8.dp else 12.dp)) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (overVideo) {
                val playhead = playback.scrubEpochSeconds ?: playback.playheadEpochSeconds
                // An empty box at the live edge, so the chips keep to the end of the row.
                if (playhead != null) BehindLiveReadout(playheadEpochSeconds = playhead, cameraName = cameraName) else Box(Modifier)
            } else {
                Text(
                    text = stringResource(Res.string.camera_timeline),
                    style = MaterialTheme.typography.headlineSmallEmphasized,
                    color = MaterialTheme.colorScheme.onSurface,
                )
            }
            Row(horizontalArrangement = Arrangement.spacedBy(ButtonGroupDefaults.ConnectedSpaceBetween)) {
                val spans = TimelineSpan.entries
                spans.forEachIndexed { index, span ->
                    val shapes = when (index) {
                        0 -> ButtonGroupDefaults.connectedLeadingButtonShapes()
                        spans.lastIndex -> ButtonGroupDefaults.connectedTrailingButtonShapes()
                        else -> ButtonGroupDefaults.connectedMiddleButtonShapes()
                    }
                    SpanChip(
                        span = span,
                        selected = span == playback.span,
                        shapes = shapes,
                        onClick = {
                            onTouch()
                            viewModel.setSpan(span)
                        },
                    )
                }
            }
        }

        RecordingTimeline(
            segments = playback.segments,
            span = playback.span,
            nowEpochSeconds = now,
            playheadEpochSeconds = playback.playheadEpochSeconds,
            scrubEpochSeconds = playback.scrubEpochSeconds,
            isLive = playback.isLive,
            onScrubStart = viewModel::onScrubStart,
            onScrub = viewModel::onScrub,
            onScrubEnd = {
                onTouch()
                viewModel.onScrubEnd()
            },
            onSeek = { epochSeconds ->
                onTouch()
                viewModel.seekTo(epochSeconds)
            },
            detections = detections,
            // A dot is a detection: play it from its start, as its Recent Activity card would.
            onDetectionTap = { startEpochSeconds ->
                onTouch()
                viewModel.playMoment(startEpochSeconds)
            },
        )

        // Step from one detection to the next without aiming for its dot: from wherever the
        // scrub, the playhead or the live edge is, each played from its start like a dot's tap.
        if (detections.isNotEmpty()) {
            val from = playback.scrubEpochSeconds ?: playback.playheadEpochSeconds ?: now
            val previous = detectionStep(detections, from, forward = false)
            val next = detectionStep(detections, from, forward = true)
            val colors = if (overVideo) {
                IconButtonDefaults.filledTonalIconButtonColors(
                    containerColor = MaterialTheme.colorScheme.surfaceContainerHigh.copy(alpha = 0.72f),
                    contentColor = Color.White,
                    disabledContainerColor = MaterialTheme.colorScheme.surfaceContainerHigh.copy(alpha = 0.35f),
                    disabledContentColor = Color.White.copy(alpha = DISABLED_DETECTION_STEP_ALPHA),
                )
            } else {
                IconButtonDefaults.filledTonalIconButtonColors(
                    containerColor = MaterialTheme.colorScheme.surfaceContainerHigh,
                    contentColor = MaterialTheme.colorScheme.primary,
                    disabledContainerColor = MaterialTheme.colorScheme.surfaceContainerLow,
                    disabledContentColor = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = DISABLED_DETECTION_STEP_ALPHA),
                )
            }
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                FilledTonalIconButton(
                    onClick = {
                        onTouch()
                        previous?.let(viewModel::playMoment)
                    },
                    enabled = previous != null,
                    shapes = IconButtonDefaults.shapes(),
                    colors = colors,
                ) {
                    Icon(imageVector = Icons.Filled.SkipPrevious, contentDescription = stringResource(Res.string.camera_previous_detection))
                }
                FilledTonalIconButton(
                    onClick = {
                        onTouch()
                        next?.let(viewModel::playMoment)
                    },
                    enabled = next != null,
                    shapes = IconButtonDefaults.shapes(),
                    colors = colors,
                ) {
                    Icon(imageVector = Icons.Filled.SkipNext, contentDescription = stringResource(Res.string.camera_next_detection))
                }
            }
        }

        val historyError = playback.historyError
        val hint = when {
            historyError != null && playback.segments.isEmpty() -> historyError.resolve()
            playback.segments.isEmpty() -> stringResource(Res.string.camera_no_recordings)
            else -> null
        }
        if (hint != null) {
            Text(
                text = hint,
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

/** Material's disabled-content alpha, for a detection step with nowhere to go. */
private const val DISABLED_DETECTION_STEP_ALPHA = 0.38f

@OptIn(ExperimentalMaterial3ExpressiveApi::class)
@Composable
internal fun SpanChip(
    span: TimelineSpan,
    selected: Boolean,
    onClick: () -> Unit,
    shapes: ToggleButtonShapes = ToggleButtonDefaults.shapes(),
) {
    ToggleButton(
        checked = selected,
        onCheckedChange = { onClick() },
        shapes = shapes,
        colors = ToggleButtonDefaults.toggleButtonColors(
            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh,
            contentColor = MaterialTheme.colorScheme.onSurfaceVariant,
            checkedContainerColor = MaterialTheme.colorScheme.primaryContainer,
            checkedContentColor = MaterialTheme.colorScheme.onPrimaryContainer,
        ),
        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp),
    ) {
        Text(
            text = stringResource(span.label),
            style = if (selected) MaterialTheme.typography.labelMediumEmphasized else MaterialTheme.typography.labelMedium,
            maxLines = 1,
        )
    }
}

/**
 * This camera's less-used settings, kept out of the page itself: the polygon editor — what
 * Google Home calls activity zones and Frigate calls masks — and tagging the cars in view by
 * hand, reached from the header rather than cards competing with the timeline and recent
 * activity for the eye. Then the switch for the "stats for nerds" panel over the video
 * ([statsShown], [onToggleStats]), where every video player keeps it, and last, where the platform
 * has one, the way into the mini player ([onPictureInPicture]; null hides it).
 *
 * The full-screen player's chrome carries the same menu, in its own [tint], and is told through
 * [onOpenChange] while the menu is open so it doesn't fade away from under it.
 */
@OptIn(ExperimentalMaterial3ExpressiveApi::class)
@Composable
private fun CameraOverflowMenu(
    onEditDetectionZones: () -> Unit,
    onTagCars: () -> Unit,
    statsShown: Boolean,
    onToggleStats: () -> Unit,
    onPictureInPicture: (() -> Unit)? = null,
    tint: Color = MaterialTheme.colorScheme.primary,
    onOpenChange: (Boolean) -> Unit = {},
) {
    var expanded by remember { mutableStateOf(false) }
    val setExpanded: (Boolean) -> Unit = { open ->
        expanded = open
        onOpenChange(open)
    }
    Box {
        IconButton(onClick = { setExpanded(true) }, shapes = IconButtonDefaults.shapes(), modifier = Modifier.size(48.dp)) {
            Icon(
                imageVector = Icons.Filled.MoreVert,
                contentDescription = stringResource(Res.string.common_more_options),
                tint = tint,
            )
        }
        DropdownMenu(
            expanded = expanded,
            onDismissRequest = { setExpanded(false) },
            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh,
            shape = RoundedCornerShape(20.dp),
        ) {
            DropdownMenuItem(
                text = { Text(text = stringResource(Res.string.camera_menu_detection_zones), style = MaterialTheme.typography.labelLarge) },
                leadingIcon = { Icon(imageVector = Icons.Filled.CropFree, contentDescription = null, tint = MaterialTheme.colorScheme.primary) },
                onClick = {
                    setExpanded(false)
                    onEditDetectionZones()
                },
            )
            DropdownMenuItem(
                text = { Text(text = stringResource(Res.string.camera_menu_tag_cars), style = MaterialTheme.typography.labelLarge) },
                leadingIcon = { Icon(imageVector = Icons.Filled.DirectionsCar, contentDescription = null, tint = MaterialTheme.colorScheme.primary) },
                onClick = {
                    setExpanded(false)
                    onTagCars()
                },
            )
            DropdownMenuItem(
                text = {
                    Text(
                        text = stringResource(if (statsShown) Res.string.camera_menu_stats_hide else Res.string.camera_menu_stats_show),
                        style = MaterialTheme.typography.labelLarge,
                    )
                },
                leadingIcon = { Icon(imageVector = Icons.Filled.QueryStats, contentDescription = null, tint = MaterialTheme.colorScheme.primary) },
                onClick = {
                    setExpanded(false)
                    onToggleStats()
                },
            )
            if (onPictureInPicture != null) {
                DropdownMenuItem(
                    text = { Text(text = stringResource(Res.string.camera_picture_in_picture), style = MaterialTheme.typography.labelLarge) },
                    leadingIcon = { Icon(imageVector = Icons.Filled.PictureInPictureAlt, contentDescription = null, tint = MaterialTheme.colorScheme.primary) },
                    onClick = {
                        setExpanded(false)
                        onPictureInPicture()
                    },
                )
            }
        }
    }
}

@Composable
private fun RecentMomentCard(
    item: MomentItem,
    onClick: () -> Unit,
    onTagCar: () -> Unit,
    shape: RoundedCornerShape = RoundedCornerShape(20.dp),
) {
    val p = item.presentation
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(shape)
            .background(MaterialTheme.colorScheme.surfaceContainer)
            .clickable(onClick = onClick)
            .padding(12.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            modifier = Modifier
                .size(64.dp)
                .clip(RoundedCornerShape(14.dp))
                .background(MaterialTheme.colorScheme.surfaceContainerHigh),
            contentAlignment = Alignment.Center,
        ) {
            // Coil rides the app's authenticated Ktor client, which is what lets this hit Frigate's thumbnail endpoint.
            val thumbnailUrl = item.thumbnailUrl
            if (thumbnailUrl != null) {
                // Cached by the detection, not the route-bearing URL, and fetched afresh once it has ended.
                val platformContext = LocalPlatformContext.current
                val request = remember(platformContext, thumbnailUrl, item.event.id, item.event.isInProgress) {
                    eventThumbnailRequest(platformContext, thumbnailUrl, item.event.id, item.event.isInProgress)
                }
                AsyncImage(model = request, contentDescription = null, contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
            } else {
                Icon(imageVector = Icons.Filled.Videocam, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text(text = p.title.resolve(), style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.onSurface, maxLines = 1)
                Text(text = p.timeLabel.resolve(), style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Text(
                // A folded parked-car moment spans hours, which isn't a clip length: say how often it was seen instead.
                text = UiText.Joined(
                    parts = listOfNotNull(p.dateGroup, p.sightingsLabel ?: p.durationLabel?.let { UiText.of(Res.string.camera_moment_clip_length, it) }),
                    separator = UiText.of(Res.string.common_dot_separator),
                ).resolve(),
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1,
            )
            if (item.canTagCar) TagCarButton(onClick = onTagCar, modifier = Modifier.padding(top = 4.dp))
        }
    }
}
