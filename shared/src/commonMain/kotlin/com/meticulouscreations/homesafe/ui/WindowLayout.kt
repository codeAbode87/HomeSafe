package com.meticulouscreations.homesafe.ui

import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.runtime.Composable
import androidx.compose.runtime.ReadOnlyComposable
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.coerceAtLeast
import androidx.compose.ui.unit.dp
import com.meticulouscreations.homesafe.ui.components.LocalPictureInPicture

/**
 * Stands in for the window's own shape in [isCompactLandscape]: null, the default, asks the
 * window. A test or a preview provides true or false to lay a screen out for a phone on its side
 * (or upright) whatever size it is actually rendered at.
 *
 * A local because the window's shape is ambient in exactly the way [LocalWindowInfo] is: every
 * screen that asks reads the same answer, and nothing in the app itself ever provides this. (The
 * mini player, [LocalPictureInPicture], outranks it.)
 */
val LocalCompactLandscape = compositionLocalOf<Boolean?> { null }

/** Material's "compact" window height: shorter than this, stacked chrome leaves no room for content. */
private val COMPACT_HEIGHT = 480.dp

/**
 * Material's "medium" window width, which every phone on its side reaches (the smallest are 640dp
 * long). Narrower than this there is no room to stand two panes side by side, however short the
 * window is.
 */
private val SIDE_BY_SIDE_WIDTH = 600.dp

/**
 * Whether the window is a phone on its side: wider than tall, too short to stack a top bar, a
 * page and a bottom nav, and wide enough to put things side by side instead. The layouts that
 * change with rotation key off this one answer — the shell moves its nav to the side, the camera
 * screen gives the whole window to the video, the editors stand their picture beside their tools
 * — so they change together. A tablet or a desktop window in landscape is tall enough to keep
 * the upright arrangement and is not "compact"; half a phone's screen in split-screen is short
 * but not wide, and keeps it too.
 *
 * Read from the window rather than a device orientation: a resized desktop window that is short
 * and wide wants the same layout. The mini player ([LocalPictureInPicture]) is too small to be
 * either, and is taken as this: it is a camera's video and nothing else, as on a phone on its side.
 */
@Composable
@ReadOnlyComposable
fun isCompactLandscape(): Boolean {
    if (LocalPictureInPicture.current) return true
    LocalCompactLandscape.current?.let { return it }
    val size = LocalWindowInfo.current.containerSize
    if (size.width <= size.height) return false
    return with(LocalDensity.current) { size.height.toDp() < COMPACT_HEIGHT && size.width.toDp() >= SIDE_BY_SIDE_WIDTH }
}

/** Stands in for the window in [showsTwoPanes], as [LocalCompactLandscape] does in [isCompactLandscape]: null asks the window. */
val LocalTwoPanes = compositionLocalOf<Boolean?> { null }

/**
 * Wide enough for a list and the page it opens to stand side by side, each at a width it reads
 * well at: Material's "expanded" width, near enough, and a little under, so an 11-inch iPad held
 * upright (834pt) gets them too, as the system's own Settings does there.
 */
private val TWO_PANE_WIDTH = 800.dp

/**
 * Whether the window is a tablet's, or a desktop's, with room for two panes: Settings' list beside
 * the page a row opens, a camera's video beside what it has seen. Never a phone on its side
 * ([isCompactLandscape]), which is wide but has no height for either pane's header and content.
 */
@Composable
@ReadOnlyComposable
fun showsTwoPanes(): Boolean {
    LocalTwoPanes.current?.let { return it }
    return !isCompactLandscape() && windowWidth() - LocalShellSidebarWidth.current >= TWO_PANE_WIDTH
}

/** Stands in for the window in [showsSidebar], as [LocalTwoPanes] does in [showsTwoPanes]: null asks the window. */
val LocalSidebar = compositionLocalOf<Boolean?> { null }

/**
 * Material's "expanded" width: a laptop's or a desktop's window, a tablet on its side. From here
 * there is room for a list of every destination down the side, and a nav floating over the foot
 * of each page (built for a thumb) is the wrong thing for a pointer.
 */
private val SIDEBAR_WINDOW_WIDTH = 840.dp

/**
 * Whether the shell lists its destinations in a sidebar down the start edge, the drawer's apps
 * among them, instead of a nav along the bottom and a drawer behind a menu button: a desktop's
 * window, a tablet on its side, a phone unfolded flat. Never a phone on its side
 * ([isCompactLandscape]), which is wide but has no height to spare for a list down it.
 */
@Composable
@ReadOnlyComposable
fun showsSidebar(): Boolean {
    LocalSidebar.current?.let { return it }
    return !isCompactLandscape() && windowWidth() >= SIDEBAR_WINDOW_WIDTH
}

/**
 * How much of the window's width the shell's sidebar takes ([showsSidebar]), for whatever lays
 * itself out by the window to take off: the shell provides it around its content, and it is zero
 * everywhere else (no sidebar, or put away).
 */
val LocalShellSidebarWidth = compositionLocalOf { 0.dp }

/**
 * How wide an app from the drawer lets its pages grow before it centres them: they were laid out
 * for a phone, and a card stretched across a laptop's window puts its words a long way apart.
 */
val APP_PAGE_MAX_WIDTH = 760.dp

/**
 * The gutter either side of an app's pages that centres them at [maxWidth] in the [available]
 * width the app has (less [reserved] for a nav of its own at the side), and none where there is no
 * more room than that: nothing on a phone. Added to the padding the app hands its pages, so each
 * still scrolls across the whole width, under a wheel anywhere over it. From the app's own
 * constraints rather than the window: beside the shell's sidebar, or drawn in a test's phone-sized box.
 */
fun appPageGutter(available: Dp, reserved: Dp = 0.dp, maxWidth: Dp = APP_PAGE_MAX_WIDTH): Dp =
    ((available - reserved - maxWidth) / 2).coerceAtLeast(0.dp)

/** The window's width, system bars and cutouts included. */
@Composable
@ReadOnlyComposable
fun windowWidth(): Dp = with(LocalDensity.current) { LocalWindowInfo.current.containerSize.width.toDp() }

/** The window's height, system bars and cutouts included. */
@Composable
@ReadOnlyComposable
fun windowHeight(): Dp = with(LocalDensity.current) { LocalWindowInfo.current.containerSize.height.toDp() }

/**
 * The largest 16:9 box that fits the space on offer, whichever way round the space is: full
 * width under a tall space (a phone upright), full height in a wide one (a phone on its side,
 * whose screen is wider than 16:9). The parent must not force a size on it — a [androidx.compose.foundation.layout.Box]
 * child, not a `fillMaxWidth()` one.
 */
fun Modifier.fitVideo(): Modifier = aspectRatio(VIDEO_ASPECT)

/** Every camera's picture is shown 16:9 (see CameraStreamPlayer: the players stretch to fill). */
const val VIDEO_ASPECT = 16f / 9f
