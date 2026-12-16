package com.meticulouscreations.homesafe.ui.components

import androidx.compose.animation.core.animate
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.calculateCentroid
import androidx.compose.foundation.gestures.calculateCentroidSize
import androidx.compose.foundation.gestures.calculatePan
import androidx.compose.foundation.gestures.calculateZoom
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.PointerInputScope
import androidx.compose.ui.input.pointer.changedToDown
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChangeIgnoreConsumed
import androidx.compose.ui.input.pointer.positionChanged
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.unit.IntSize
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch
import kotlin.math.abs

/**
 * Scale and pan for a pinch-zoomable surface, kept within bounds: never smaller than [minScale]
 * (1x, unless the picture is larger than its box), never larger than [maxScale], and never panned
 * far enough to show an empty edge of the viewport.
 *
 * Two nodes take part. The *viewport* receives the touches and clips ([Modifier.pinchZoomGestures]);
 * the *content* sits centred inside it and is what grows ([Modifier.pinchZoomContent]). They may be
 * the same size, or the viewport may be larger — a 16:9 video letterboxed in a portrait screen —
 * in which case the content stays centred on an axis until it has grown past the viewport there,
 * and only then can be panned along it.
 *
 * Left alone the content sits at its [rest]: 1x and centred, unless told otherwise ([restOn]). A
 * camera page rests on the crop the camera was framed with, drawn by this zoom rather than by
 * cutting the picture down, so a pinch can still reach the whole picture around it.
 *
 * The edges a pan stops at are the picture's: the content's own box unless [restOn] says the
 * picture drawn in it is larger (a picture filling a box of another shape, spilling past it) or
 * smaller (one shown whole between bars). A picture larger than its box can also be pinched out
 * past 1x until the whole of it is in the box ([minScale]): every pixel of a picture filling the
 * frame, not only those the frame shows.
 */
@Stable
class PinchZoomState(private val maxScale: Float = DEFAULT_MAX_SCALE) {
    var scale by mutableFloatStateOf(1f)
        private set

    /** Translation of the scaled content's centre from the viewport's centre, in pixels. */
    var offset by mutableStateOf(Offset.Zero)
        private set

    /** Where the content sits when nothing has zoomed it. */
    var rest by mutableStateOf(ZoomRest.NONE)
        private set

    /**
     * The furthest out a pinch goes: 1x, or where the whole picture fits the content's box when it
     * is larger than that box on some axis (see [restOn]).
     */
    val minScale: Float get() = minOf(1f, 1f / picture.width, 1f / picture.height)

    /** Whether the content has been moved off its [rest]: pinched, tapped or held closer, or further out. */
    val isZoomed: Boolean get() = abs(scale - rest.scale) > REST_SCALE_TOLERANCE || (offset - restOffset()).getDistance() > REST_OFFSET_TOLERANCE_PX

    // Layout sizes, not snapshot state: they're only read inside gesture and animation code.
    // Either changing can leave the current pan past the new edge, so both re-clamp it, and
    // content at rest stays at rest, wherever that now is.
    internal var viewportSize: IntSize = IntSize.Zero
        set(value) {
            val resting = !isZoomed
            field = value
            offset = if (resting) restOffset() else offset.clampedFor(scale)
        }

    internal var contentSize: IntSize = IntSize.Zero
        set(value) {
            val resting = !isZoomed
            field = value
            offset = if (resting) restOffset() else offset.clampedFor(scale)
        }

    /**
     * The part of the viewport the content is seen through, centred in it, where that is smaller
     * than the viewport: null is the whole viewport. For a surface that takes touches over more
     * than it shows (the Home quick look, which shows the picture through the card's box until it
     * is zoomed), so the pan stops where the picture ends in what is shown, and a crop the content
     * rests on keeps its place. Re-clamps as the sizes above do.
     */
    var window: IntSize? = null
        set(value) {
            if (value == field) return
            val resting = !isZoomed
            field = value
            offset = if (resting) restOffset() else offset.clampedFor(scale)
        }

    /**
     * The picture's size beside the content's box, on each axis (see [restOn]). Snapshot state,
     * as [minScale] is read from it.
     */
    private var picture by mutableStateOf(WHOLE_BOX)

    /**
     * Rests the content at [rest] from now on, with a [picture] that size beside the content's box
     * on each axis (1 where it is the box; see [cropAsZoomRest] and [pictureInBox]). Content at its
     * old rest moves straight to the new one; content zoomed somewhere else stays there, kept
     * within the picture, and goes back to the new rest when it goes back.
     */
    fun restOn(rest: ZoomRest, picture: Size = WHOLE_BOX) {
        val clamped = rest.copy(scale = rest.scale.coerceIn(1f, maxScale))
        if (clamped == this.rest && picture == this.picture) return
        val resting = !isZoomed
        this.rest = clamped
        this.picture = picture
        if (resting) {
            scale = clamped.scale
            offset = restOffset()
        } else {
            scale = scale.coerceIn(minScale, maxScale)
            offset = offset.clampedFor(scale)
        }
    }

    /** The [rest]'s shift in pixels, within the edges at its scale. */
    private fun restOffset(): Offset =
        Offset(rest.shift.x * contentSize.width, rest.shift.y * contentSize.height).clampedFor(rest.scale)

    // Drags that arrived during animateTo and haven't been folded into a frame of it yet.
    private var animating = false
    private var animationRun = 0
    private var pendingPan = Offset.Zero

    /** One increment of a pinch: zoom about [centroid] (viewport-local) by [zoomChange], then drag by [pan]. */
    fun transformBy(zoomChange: Float, pan: Offset, centroid: Offset) {
        val newScale = (scale * zoomChange).coerceIn(minScale, maxScale)
        val focal = centroid - viewportSize.center
        // Keep the content point under the fingers where it is, then let the drag move it.
        val newOffset = focal + pan - (focal - offset) * (newScale / scale)
        scale = newScale
        offset = newOffset.clampedFor(newScale)
    }

    /**
     * A one-finger drag of [pan]. Safe during [animateZoomTo]: the drag is carried on top of the
     * animation's path instead of being overwritten by its next frame.
     */
    fun panBy(pan: Offset) {
        if (animating) {
            pendingPan += pan
        } else {
            offset = (offset + pan).clampedFor(scale)
        }
    }

    /**
     * Back to the [rest], wherever that is as the animation ends: the bounds may be shrinking
     * underneath it (a quick look settling into its card), and the rest's shift is clamped by them.
     */
    suspend fun animateReset() = animateTo(rest.scale, ::restOffset)

    /** Straight back to the [rest], no animation — for a surface that is about to be shown afresh. */
    fun reset() {
        scale = rest.scale
        offset = restOffset()
        pendingPan = Offset.Zero
    }

    /**
     * A double tap or a hold at rest: [DOUBLE_TAP_SCALE] times closer than the [rest], about
     * [centroid]. Content resting as close as the zoom goes zooms out to the whole of it instead.
     */
    suspend fun animateZoomIn(centroid: Offset) {
        val closer = (rest.scale * DOUBLE_TAP_SCALE).coerceAtMost(maxScale)
        animateZoomTo(if (closer - rest.scale > REST_SCALE_TOLERANCE) closer else minScale, centroid)
    }

    /**
     * The fingers lifted after a pinch: a [rest] closer than [minScale] is a stop on the way out,
     * so a pinch let go near its scale settles back onto it rather than leaving the content just
     * off it. A pinch carried on past it reaches the whole content. Resting as far out as the zoom
     * goes needs no stop: a pinch outward ends there anyway.
     */
    suspend fun settleNearRest() {
        if (isZoomed && settlesOnRest) animateReset()
    }

    /** Whether the content is at its [rest], or near enough that letting go settles it there ([settleNearRest]). */
    val settlesOnRest: Boolean
        get() = !isZoomed || (rest.scale > minScale + REST_SCALE_TOLERANCE && abs(scale / rest.scale - 1f) <= REST_SNAP_FRACTION)

    /** Zooms to [targetScale] with the content under [centroid] (viewport-local) staying put — a double-tap zoom. */
    suspend fun animateZoomTo(targetScale: Float, centroid: Offset) {
        val newScale = targetScale.coerceIn(minScale, maxScale)
        val focal = centroid - viewportSize.center
        val newOffset = (focal - (focal - offset) * (newScale / scale)).clampedFor(newScale)
        animateTo(newScale) { newOffset }
    }

    /** Whether the viewport and the content have both been laid out, so a gesture lands where it should. */
    val isLaidOut: Boolean get() = viewportSize != IntSize.Zero && contentSize != IntSize.Zero

    /** To [targetScale] and the offset [targetOffset] gives, asked again each frame. */
    private suspend fun animateTo(targetScale: Float, targetOffset: () -> Offset) {
        val fromScale = scale
        val fromOffset = offset
        var drift = Offset.Zero
        // A newer animation may start before this one's cancellation reaches its finally.
        val run = ++animationRun
        animating = true
        try {
            animate(0f, 1f) { t, _ ->
                scale = fromScale + (targetScale - fromScale) * t
                val path = fromOffset + (targetOffset() - fromOffset) * t
                // Clamped per frame: the viewport may be growing underneath the animation. Drift
                // the clamp cut off is dropped, so dragging back moves the picture straight away.
                offset = (path + drift + pendingPan).clampedFor(scale)
                drift = offset - path
                pendingPan = Offset.Zero
            }
        } finally {
            if (run == animationRun) {
                animating = false
                // A drag that landed after the last frame.
                offset = (offset + pendingPan).clampedFor(scale)
                pendingPan = Offset.Zero
            }
        }
    }

    private fun Offset.clampedFor(scale: Float): Offset {
        val shown = window ?: viewportSize
        val maxX = ((contentSize.width * picture.width * scale - shown.width) / 2f).coerceAtLeast(0f)
        val maxY = ((contentSize.height * picture.height * scale - shown.height) / 2f).coerceAtLeast(0f)
        return Offset(x.coerceIn(-maxX, maxX), y.coerceIn(-maxY, maxY))
    }

    private val IntSize.center: Offset get() = Offset(width / 2f, height / 2f)

    companion object {
        const val DEFAULT_MAX_SCALE = 5f
        const val DOUBLE_TAP_SCALE = 2.5f

        /** A picture that is its content's box exactly. */
        val WHOLE_BOX = Size(1f, 1f)

        /** How near the [rest] counts as at it: an animation back can end a hair off. */
        private const val REST_SCALE_TOLERANCE = 0.001f
        private const val REST_OFFSET_TOLERANCE_PX = 0.5f

        /** How near the [rest]'s scale a pinch let go settles onto it ([settleNearRest]), as a fraction of that scale. */
        private const val REST_SNAP_FRACTION = 0.1f
    }
}

/**
 * Where a [PinchZoomState]'s content sits when nothing has zoomed it: [scale] times its size, its
 * middle shifted by [shift] from the viewport's, in fractions of the content's own (unscaled)
 * width and height, positive right and down. In fractions so that it holds whatever size the
 * content is laid out at.
 */
@Immutable
data class ZoomRest(val scale: Float = 1f, val shift: Offset = Offset.Zero) {
    companion object {
        /** 1x and centred. */
        val NONE = ZoomRest()
    }
}

@Composable
fun rememberPinchZoomState(maxScale: Float = PinchZoomState.DEFAULT_MAX_SCALE): PinchZoomState = remember { PinchZoomState(maxScale) }

/** Scales and pans this node by [state], about its centre. It must be centred in the viewport, which clips. */
fun Modifier.pinchZoomContent(state: PinchZoomState): Modifier = onSizeChanged { state.contentSize = it }
    .graphicsLayer {
        scaleX = state.scale
        scaleY = state.scale
        translationX = state.offset.x
        translationY = state.offset.y
    }

/**
 * Makes this node the viewport: pinch to zoom, and — only once zoomed in — one-finger drag to pan.
 * At 1x a single-finger drag is deliberately left alone so an enclosing scroll container still
 * scrolls over the surface. Taps are never consumed, so tap handlers on descendants keep working.
 *
 * [onPinchEnded] runs when the fingers lift after a pinch or pan this node handled, as the
 * content settles back onto its rest if it was let go near it ([PinchZoomState.settleNearRest]).
 */
fun Modifier.pinchZoomGestures(state: PinchZoomState, onPinchEnded: () -> Unit = {}): Modifier =
    onSizeChanged { state.viewportSize = it }
        .pointerInput(state, onPinchEnded) {
            coroutineScope {
                detectPinch(
                    isZoomed = { state.isZoomed },
                    onPinchStarted = { true },
                    onPinch = state::transformBy,
                    onPinchEnded = {
                        launch { state.settleNearRest() }
                        onPinchEnded()
                    },
                )
            }
        }

/**
 * The one-finger ways into a zoom, for a node that lies over the content and fills the viewport
 * of [state] (so its touches are viewport-local). A double tap zooms in on the tapped spot, or
 * back to rest ([PinchZoomState.animateZoomIn], [PinchZoomState.animateReset]). Holding a
 * finger down zooms in on the held spot, and that finger can carry straight on into dragging the
 * picture without lifting; a hold on a picture already zoomed in only takes hold of it to drag.
 * A single tap is [onTap]'s.
 *
 * [onHoldZoom] runs as a hold zooms in — the place for a haptic tick.
 *
 * [onEdgeTap] has first refusal of the taps that land in the surface's outer thirds ([tapEdgeAt]),
 * which is where a video player steps back and forward: it is told the edge and how many taps
 * there were (2 for a double tap, 1 for a single one) and returns whether it took them. Taps it
 * leaves are what they would have been without it. Taking single taps is how a run of quick taps
 * keeps stepping: the odd one out arrives as a tap of its own, once the wait for its pair is up.
 *
 * The callbacks key the gesture node, so hand it remembered ones: fresh lambdas would restart it
 * under a finger.
 */
fun Modifier.zoomTapGestures(
    state: PinchZoomState,
    onTap: () -> Unit,
    onHoldZoom: () -> Unit = {},
    onEdgeTap: ((edge: TapEdge, taps: Int) -> Boolean)? = null,
): Modifier =
    pointerInput(state, onTap, onHoldZoom, onEdgeTap) {
        val takenByEdge = { at: Offset, taps: Int ->
            val edge = tapEdgeAt(at.x, size.width)
            edge != null && onEdgeTap != null && onEdgeTap(edge, taps)
        }
        // Whether the press now down has turned into a hold.
        var held = false
        coroutineScope {
            // Alongside the tap detector rather than inside it: once a long press has fired, that
            // detector only swallows what the finger does next. Those moves are taken here whether
            // or not it got to them first. Undispatched, so it is listening before this block
            // returns: pointer input starts on the first touch it is sent, and a watcher launched
            // the ordinary way would miss that finger landing, and with it the whole first gesture.
            launch(start = CoroutineStart.UNDISPATCHED) {
                detectHeldDrag(
                    isHeld = { held },
                    requireUnconsumed = false,
                    onDrag = state::panBy,
                    onReleased = { held = false },
                )
            }
            detectTapGestures(
                onTap = { tapAt -> if (!takenByEdge(tapAt, 1)) onTap() },
                onDoubleTap = { tapAt ->
                    if (!takenByEdge(tapAt, 2)) {
                        launch {
                            if (state.isZoomed) state.animateReset() else state.animateZoomIn(tapAt)
                        }
                    }
                },
                onLongPress = { pressAt ->
                    held = true
                    if (!state.isZoomed) {
                        onHoldZoom()
                        launch { state.animateZoomIn(pressAt) }
                    }
                },
            )
        }
    }

/** The outer thirds of a surface, where a video player takes a double tap as a step back or forward. */
enum class TapEdge { Left, Right }

/**
 * Which edge of a surface [width] across a tap at [x] landed in, or null for the middle third.
 * Left and right as they are on the glass, whichever way the language reads: back in time is to
 * the left on every player.
 */
fun tapEdgeAt(x: Float, width: Int): TapEdge? = when {
    width <= 0 -> null
    x < width * TAP_EDGE_FRACTION -> TapEdge.Left
    x > width * (1 - TAP_EDGE_FRACTION) -> TapEdge.Right
    else -> null
}

private const val TAP_EDGE_FRACTION = 1f / 3f

/**
 * Lets the finger whose long press took hold of something carry straight on into dragging it,
 * without lifting: while [isHeld], each move of a lone finger goes to [onDrag] and is consumed,
 * so nothing behind scrolls along. [requireUnconsumed] leaves alone the moves something nearer
 * has already taken. [onReleased] runs when the fingers lift, held or not.
 */
suspend fun PointerInputScope.detectHeldDrag(
    isHeld: () -> Boolean,
    requireUnconsumed: Boolean = true,
    onDrag: (Offset) -> Unit,
    onReleased: () -> Unit = {},
) {
    awaitEachGesture {
        awaitFirstDown(requireUnconsumed = false)
        do {
            val event = awaitPointerEvent()
            val finger = event.changes.filter { it.pressed }.singleOrNull()
            if (finger != null && finger.previousPressed && !(requireUnconsumed && finger.isConsumed) && isHeld()) {
                // Not positionChange(), which is zero for a move something else has consumed.
                val delta = finger.positionChangeIgnoreConsumed()
                if (delta != Offset.Zero) {
                    onDrag(delta)
                    finger.consume()
                }
            }
        } while (event.changes.any { it.pressed })
        onReleased()
    }
}

/**
 * What a [pinchGestures] node reports. One remembered object rather than three lambdas: the
 * node is keyed on it, and a recomposition that handed it fresh lambdas would restart the
 * pointer input and drop a pinch in progress.
 */
@Stable
interface PinchGestureListener {
    /**
     * The pinch has passed touch slop, with [zoom] the amount accumulated so far (above 1 for
     * fingers spreading, below for closing). Return false to let this gesture go: nothing more is
     * reported for it and nothing is consumed, so an enclosing scroll container keeps it.
     */
    fun onPinchStarted(zoom: Float): Boolean

    /** One increment of a taken pinch, with the [centroid] in the node's own coordinates. */
    fun onPinch(zoomChange: Float, pan: Offset, centroid: Offset)

    /** The fingers lifted after a taken pinch. */
    fun onPinchEnded() {}
}

/**
 * Recognises a pinch on this node and hands it to [listener] rather than to a [PinchZoomState]
 * of its own — for a surface whose zoom is drawn somewhere else, such as a camera card whose
 * video lifts into an overlay the moment the fingers spread. Taken pinches have their moves
 * consumed; single-finger drags are never taken, so the enclosing list still scrolls.
 */
fun Modifier.pinchGestures(listener: PinchGestureListener): Modifier = pointerInput(listener) {
    detectPinch(
        isZoomed = { false },
        onPinchStarted = listener::onPinchStarted,
        onPinch = listener::onPinch,
        onPinchEnded = listener::onPinchEnded,
    )
}

private suspend fun PointerInputScope.detectPinch(
    isZoomed: () -> Boolean,
    onPinchStarted: (zoom: Float) -> Boolean,
    onPinch: (zoomChange: Float, pan: Offset, centroid: Offset) -> Unit,
    onPinchEnded: () -> Unit,
) {
    awaitEachGesture {
        var zoom = 1f
        var pan = Offset.Zero
        var pastTouchSlop = false
        // Once past slop, whether the caller took this gesture; a declined one is left alone.
        var tracking = false
        var declined = false
        var secondFingerSeen = false
        val touchSlop = viewConfiguration.touchSlop

        awaitFirstDown(requireUnconsumed = false)
        do {
            val event = awaitPointerEvent()
            val canceled = event.changes.any { it.isConsumed }
            if (!canceled && !secondFingerSeen && event.changes.count { it.pressed } >= 2) {
                // A second finger makes this a pinch, whatever it goes on to do, so no tap or
                // long press on this node should fire for it (a two-finger hold otherwise reads
                // as a long press after the platform's timeout). Consuming that finger's landing
                // stands the press down; the first finger is left alone, so a scroll container
                // tracking it is unaffected.
                secondFingerSeen = true
                event.changes.forEach { if (it.changedToDown()) it.consume() }
            }
            if (!canceled && !declined) {
                val zoomChange = event.calculateZoom()
                val panChange = event.calculatePan()

                if (!pastTouchSlop) {
                    zoom *= zoomChange
                    pan += panChange
                    val zoomMotion = abs(1 - zoom) * event.calculateCentroidSize(useCurrent = false)
                    val panMotion = pan.getDistance()
                    if (zoomMotion > touchSlop || (panMotion > touchSlop && isZoomed())) {
                        pastTouchSlop = true
                        if (onPinchStarted(zoom)) tracking = true else declined = true
                    }
                }

                if (tracking) {
                    val centroid = event.calculateCentroid(useCurrent = false)
                    if (zoomChange != 1f || panChange != Offset.Zero) {
                        onPinch(zoomChange, panChange, centroid)
                    }
                    event.changes.forEach { if (it.positionChanged()) it.consume() }
                }
            }
        } while (!canceled && event.changes.any { it.pressed })
        if (tracking) onPinchEnded()
    }
}
