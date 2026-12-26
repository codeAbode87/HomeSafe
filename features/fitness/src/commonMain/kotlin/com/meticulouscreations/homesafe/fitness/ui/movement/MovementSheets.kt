package com.meticulouscreations.homesafe.fitness.ui.movement

import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.platform.LocalInspectionMode
import com.meticulouscreations.homesafe.fitness.domain.FigureModel
import com.meticulouscreations.homesafe.fitness.domain.MovementKind
import homesafe.shared.generated.resources.Res
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import org.jetbrains.compose.resources.decodeToImageBitmap
import org.jetbrains.compose.resources.stringResource
import kotlin.concurrent.Volatile

// The pictures shared by all three finishes: a rep of each movement rendered ahead of time from a modelled
// lifter (tools/movement-render) and packed under composeResources/files/movement/<kind>/<model>/, read
// here and played back in ExerciseFigure.kt.

/** How many frames a rendered rep has, from its easy end (the first) to its hard end (the last), and how many of them a sheet has to a row. */
internal const val SHEET_FRAMES = 25
internal const val SHEET_COLUMNS = 5

/** Where the middle of a working head is in one frame: [x] and [y] as shares of the frame from its top left. [role] is as [Movement.work] gives it. */
internal class FrameAnchor(val head: HeadId, val right: Boolean, val role: Float, val x: Float, val y: Float)

/**
 * One movement's rep as it was rendered. [body] is the lit lifter and their equipment on a clear
 * ground, [SHEET_FRAMES] frames in a grid; [muscle] the same frames smaller, with the
 * prime movers in red, synergists in green and the marble pattern in blue. [anchors] says, frame by frame, where each of those muscles is.
 */
@Stable
internal class MovementSheets(val body: ImageBitmap, val muscle: ImageBitmap, val anchors: List<List<FrameAnchor>>) {
    /** A frame's side in each sheet, in its pixels. */
    val bodyFrame: Int = body.width / SHEET_COLUMNS
    val muscleFrame: Int = muscle.width / SHEET_COLUMNS

    /** The heads to call out by name: the ones that do the lift and the ones that help it, head to toe as the body lists them. */
    val named: Set<HeadId> = anchors.flatten().filter { it.role >= SYNERGIST }.map { it.head }.sortedBy { it.ordinal }.toSet()
}

/** Reads a movement's `anchors.json`. */
internal object MovementAnchors {
    @Serializable
    private class Entry(val head: String = "", val side: String = "", val role: String = "", val x: Float = 0f, val y: Float = 0f)

    private val json = Json { ignoreUnknownKeys = true }

    /**
     * The anchors of every frame. A head or a role this build doesn't know (the pictures are
     * made apart from the app, and may run ahead of it) is left out, not failed on.
     */
    fun parse(text: String): List<List<FrameAnchor>> = json.decodeFromString<List<List<Entry>>>(text).map { frame ->
        frame.mapNotNull { entry ->
            val head = HeadId.entries.firstOrNull { it.name == entry.head } ?: return@mapNotNull null
            val role = when (entry.role) {
                "prime" -> PRIME_MOVER
                "synergist" -> SYNERGIST
                "stabilizer" -> STABILIZER
                else -> return@mapNotNull null
            }
            FrameAnchor(head, right = entry.side == "r", role, entry.x, entry.y)
        }
    }
}

/** Something read from the app's resources, which takes a moment and may not be there. */
internal sealed interface Loaded<out T> {
    data object Loading : Loaded<Nothing>

    /** Not packed with this build, or unreadable: something else has to be shown. */
    data object Missing : Loaded<Nothing>

    class Ready<T>(val value: T) : Loaded<T>
}

internal data class MovementKey(val kind: MovementKind, val model: FigureModel) {
    val folder: String get() = MovementCatalog.folder(kind, model)
}

/**
 * The rendered pictures, read once and kept: every movement's badge (a list shows a dozen at
 * once, and each is small), and the sheets of one movement only, the last one asked for. A
 * decoded body sheet is twenty-five megabytes, so only a figure drawn large asks for them,
 * asking for another movement's lets the last go, and so does the last such figure leaving the
 * screen ([hold], [letGo]).
 */
internal object MovementPictures {
    private val badgeLock = Mutex()
    private val sheetLock = Mutex()

    // Replaced whole under their locks, so that they can be read without one.
    @Volatile
    private var badges: Map<MovementKey, Loaded<ImageBitmap>> = emptyMap()

    @Volatile
    private var sheets: Pair<MovementKey, MovementSheets>? = null

    @Volatile
    private var noSheets: Set<MovementKey> = emptySet()

    /** How many figures on screen are drawn from the sheets. Counted on the main thread, by [hold] and [letGo]. */
    private var holders = 0

    /** A figure that draws from the sheets has come on screen. */
    fun hold() {
        holders++
    }

    /** One has left: with none on screen, the sheets are let go of (one still being read is kept until the next figure has come and gone). */
    fun letGo() {
        holders = (holders - 1).coerceAtLeast(0)
        if (holders == 0) sheets = null
    }

    /** [key]'s badge if it has been read already, so a row scrolled back to has it at once. */
    fun heldBadge(key: MovementKey): Loaded<ImageBitmap>? = badges[key]

    fun heldSheets(key: MovementKey): Loaded<MovementSheets>? = when {
        sheets?.first == key -> sheets?.second?.let { Loaded.Ready(it) }
        key in noSheets -> Loaded.Missing
        else -> null
    }

    suspend fun badge(key: MovementKey): Loaded<ImageBitmap> = heldBadge(key) ?: badgeLock.withLock {
        heldBadge(key) ?: read { Res.readBytes("${key.folder}/badge.webp").decodeToImageBitmap() }.also { badges = badges + (key to it) }
    }

    suspend fun sheets(key: MovementKey): Loaded<MovementSheets> = heldSheets(key) ?: sheetLock.withLock {
        heldSheets(key) ?: read {
            val folder = key.folder
            val anchors = MovementAnchors.parse(Res.readBytes("$folder/anchors.json").decodeToString())
            val body = Res.readBytes("$folder/body.webp").decodeToImageBitmap()
            val muscle = Res.readBytes("$folder/muscle.webp").decodeToImageBitmap()
            // A sheet that isn't the grid it is read as would be drawn as rubbish: better the stand-in.
            check(anchors.size == SHEET_FRAMES && body.width == body.height && muscle.width == muscle.height && body.width >= SHEET_COLUMNS && muscle.width >= SHEET_COLUMNS)
            MovementSheets(body, muscle, anchors)
        }.also { read ->
            when (read) {
                is Loaded.Ready -> sheets = key to read.value
                else -> noSheets = noSheets + key
            }
        }
    }

    private inline fun <T> read(block: () -> T): Loaded<T> = try {
        Loaded.Ready(block())
    } catch (e: CancellationException) {
        throw e
    } catch (_: Exception) {
        // No such file (this movement's frames aren't packed yet), or one that can't be decoded. An Error (out of
        // memory decoding a sheet, say) is neither, and is left to be thrown: it says nothing about the file.
        Loaded.Missing
    }
}

/** [key]'s badge, read off the main thread the first time it is asked for. */
@Composable
internal fun rememberMovementBadge(key: MovementKey): Loaded<ImageBitmap> = rememberLoaded(key, Badges)

/** [key]'s sheets, kept in memory for as long as this is on screen. */
@Composable
internal fun rememberMovementSheets(key: MovementKey): Loaded<MovementSheets> {
    DisposableEffect(Unit) {
        MovementPictures.hold()
        onDispose { MovementPictures.letGo() }
    }
    return rememberLoaded(key, Sheets)
}

/** One of the two things [MovementPictures] keeps: what it has already, and how to read it. */
private interface Kept<T> {
    fun held(key: MovementKey): Loaded<T>?

    suspend fun read(key: MovementKey): Loaded<T>
}

private object Badges : Kept<ImageBitmap> {
    override fun held(key: MovementKey) = MovementPictures.heldBadge(key)

    override suspend fun read(key: MovementKey) = MovementPictures.badge(key)
}

private object Sheets : Kept<MovementSheets> {
    override fun held(key: MovementKey) = MovementPictures.heldSheets(key)

    override suspend fun read(key: MovementKey) = MovementPictures.sheets(key)
}

@Composable
private fun <T> rememberLoaded(key: MovementKey, kept: Kept<T>): Loaded<T> {
    // Layoutlib captures the first frame before LaunchedEffect can deliver the sheets.
    if (LocalInspectionMode.current) {
        // A composable resource lookup installs the preview context needed by Res.readBytes.
        stringResource(key.kind.label)
        return remember(key, kept) { runBlocking { kept.read(key) } }
    }

    val state = remember(key, kept) { mutableStateOf(kept.held(key) ?: Loaded.Loading) }
    LaunchedEffect(key, kept) {
        if (state.value != Loaded.Loading) return@LaunchedEffect
        state.value = withContext(Dispatchers.Default) { kept.read(key) }
    }
    return state.value
}
