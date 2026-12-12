package com.meticulouscreations.homesafe.domain.model

import com.meticulouscreations.homesafe.text.UiText
import com.meticulouscreations.homesafe.text.asUiText
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.common_list_separator
import homesafe.shared.generated.resources.moments_cameras_separator
import homesafe.shared.generated.resources.moments_clip_count
import homesafe.shared.generated.resources.moments_sighting_count
import homesafe.shared.generated.resources.moments_since
import homesafe.shared.generated.resources.moments_title_came_and_went
import kotlinx.datetime.LocalDate
import kotlinx.datetime.TimeZone

/**
 * Folds the feed's detections into what a person would call one thing happening.
 *
 * Why (seen on the Moments tab, 2026-09-22): someone pottering in the backyard for a minute came
 * out as five identical "Person detected · Backyard" cards between 6:55 and 6:56 PM, because
 * Frigate ends a person's event whenever it loses them behind a chair and starts a new one when
 * they step out again. And the household's own cars, which the classifier names, drowned the
 * evening: Andrew's Tesla had eight cards between 5:51 and 6:30 PM for pulling in, moving and
 * heading out again. [mergeVehicleVisits] already folds one vehicle's re-detections at one spot;
 * this folds what it leaves.
 *
 * - A **visit** is detections of one kind (Frigate's label) on one camera, each starting within
 *   [VISIT_GAP_SECONDS] of the last one ending. Short, so a second visit ten minutes later is a
 *   card of its own.
 * - A **routine** stretch is a household car's comings and goings: every sighting of one named car
 *   ([isHouseholdCar]), on any camera, within [ROUTINE_GAP_SECONDS] of the one before. Long,
 *   because the point is to get the family's cars out of the way, not to account for them.
 * - A **take** is detections within a visit whose spans overlap: one stretch of the camera's
 *   footage. Frigate tracks each object on its own, so two people crossing the lawn together, or
 *   one it lost and re-found while still tracking the first sighting, are several events whose
 *   clips all show the same seconds of video. Seen on the Front Yard, 2026-09-26: a card opened
 *   onto "3 clips" at 7:55 PM (0:22, 0:13 and 0:07) that played the same two people three times.
 *   A visit lists its takes, not its detections, and a visit of one take is an ordinary card.
 * - **One person, two cameras.** Someone crossing the Front Yard to the Front Door was two cards,
 *   one per camera, and two notifications. Cameras the relay links ([CameraLinks], the relay's
 *   `LINKED_CAMERAS`) share a person's visit: a person on one joins a person visit on a linked
 *   camera that is still going or was last seen within [CROSS_CAMERA_GAP_SECONDS], unless both
 *   have names and they differ. The visit then spans both cameras and plays the yard, then the
 *   door. Only people link: a car or a dog at the door is the door's own.
 */
object MomentVisits {
    /** A detection starting this soon after the last one of its kind on its camera ended continues that visit. */
    const val VISIT_GAP_SECONDS = 3.0 * 60.0

    /**
     * A person on a linked camera this soon after the visit's latest sighting is the same person
     * walking on. Mirrors the relay's LINK_GAP_SECONDS, an estimate of the walk from the yard to
     * the door; the two must agree, or a visit the notification told as one splits in the feed.
     */
    const val CROSS_CAMERA_GAP_SECONDS = 90.0

    /** A household car seen again this soon after its last sighting is part of the same routine stretch. */
    const val ROUTINE_GAP_SECONDS = 60.0 * 60.0

    /**
     * Sub-labels that are not a name: Frigate's reserved classifier category (shown as "Not ours"
     * in the labelling screen), the key that name would slug to, and Frigate's unknown-face marker.
     */
    internal val NOT_A_NAME = setOf(ClassifierDataset.NONE_CATEGORY, "not_ours", FaceLibrary.UNKNOWN_GUESS)

    /**
     * Whether [name] — a sub-label, or a classifier category that would become one — is one of the
     * [NOT_A_NAME] placeholders, in any case. The one test for it: what the feed calls unnamed and
     * what the tag picker won't offer as a known car have to agree, or a car tagged with a
     * placeholder would go on reading "Car".
     */
    fun isPlaceholderName(name: String): Boolean = name.lowercase() in NOT_A_NAME
}

/** Frigate put a name to it — a registered face, a classified car, a known plate — and not one of the placeholders in [MomentVisits.NOT_A_NAME]. */
val MomentEvent.isFamiliar: Boolean
    get() = !subLabel.isNullOrBlank() && !MomentVisits.isPlaceholderName(subLabel)

/** One of the household's cars: a vehicle the classifier put a name to. */
val MomentEvent.isHouseholdCar: Boolean get() = category == MomentCategory.VEHICLES && isFamiliar

/**
 * A car the classifier left unnamed, which the feed calls plain "Car": the same [isFamiliar] rule
 * that makes a named one household, on the one label the known-cars model runs on. What can be
 * tagged as one of the household's cars (see [CarTagging]).
 */
val MomentEvent.isGenericCar: Boolean get() = label.equals(CarTagging.CAR_LABEL, ignoreCase = true) && !isFamiliar

enum class VisitKind {
    /** One detection, or several that overlap into one [MomentTake]: drawn as the ordinary card. */
    SINGLE,

    /**
     * Several takes of one kind on one camera close together, or a person's on two linked cameras
     * (one take each is two clips): one card that can open onto its clips.
     */
    VISIT,

    /** A household car's comings and goings: a quiet row that can open onto its sightings. */
    ROUTINE,
}

/**
 * One entry in the feed: a detection, or several folded together. [events] are oldest first.
 * Never empty.
 */
data class MomentVisit(val kind: VisitKind, val events: List<MomentEvent>) {
    init {
        require(events.isNotEmpty()) { "a visit needs at least one detection" }
    }

    /**
     * The visit's stretches of footage, oldest first: what its card opens onto. A routine's
     * sightings are on several cameras, so each is a take of its own.
     */
    val takes: List<MomentTake> = if (kind == VisitKind.ROUTINE) events.map { MomentTake(listOf(it)) } else events.intoTakes()

    /** Stable while the visit grows newer clips: the first detection's id. What the feed keys the entry on. */
    val key: String get() = events.first().id

    /**
     * What a tap plays and whose thumbnail stands for the entry: the first take's clip that can
     * play, since how a visit started — someone arriving, a car pulling in — is what the card is about.
     */
    val lead: MomentEvent get() = takes.map { it.lead }.firstOrNull { it.hasClip } ?: events.first()

    val startEpochSeconds: Double get() = events.first().startEpochSeconds

    /** When the last detection ended; null while any of them is still in progress. */
    val endEpochSeconds: Double?
        get() = if (events.any { it.isInProgress }) null else events.maxOf { it.endEpochSeconds ?: it.startEpochSeconds }

    /** When the newest detection started: where the entry sorts in a newest-first feed. */
    val latestStartEpochSeconds: Double get() = events.maxOf { it.startEpochSeconds }

    /**
     * The cameras it was seen on, in the order it reached them. More than one only for a person
     * who walked between linked cameras ([CameraLinks]); a routine's are listed in its location instead.
     */
    val cameras: List<String> get() = events.map { it.cameraName }.distinct()

    /** Any detection in it was put a name to. Frigate names a face a few seconds in, so one named clip vouches for the visit. */
    val isFamiliar: Boolean get() = events.any { it.isFamiliar }

    /** The best-scored name among its detections, when any has one. */
    val subLabel: String? get() = events.filter { it.isFamiliar }.maxByOrNull { it.subLabelScore ?: 0.0 }?.subLabel
}

/**
 * Detections of one visit whose spans overlap: the same seconds of one camera's footage, which
 * every one of their clips shows. [events] are oldest first. Never empty.
 */
data class MomentTake(val events: List<MomentEvent>) {
    init {
        require(events.isNotEmpty()) { "a take needs at least one detection" }
    }

    /**
     * The clip that plays for the take: the one covering the most of it — one still in progress,
     * else the longest, the earliest on a tie — among those with a clip.
     */
    val lead: MomentEvent
        get() = events.filter { it.hasClip }.maxByOrNull { it.durationSeconds ?: Double.POSITIVE_INFINITY } ?: events.first()
}

/**
 * Splits one visit's detections — one label, on one camera or a person's on linked cameras — into
 * takes: walking oldest first, a detection starting before its camera's take so far has ended (or
 * while any of it is still in progress) is more of the same footage. Overlapping detections are
 * the same footage only on the same camera: the yard and the door at once are two clips. Takes
 * stay oldest first, so a visit plays the yard and then the door.
 */
internal fun List<MomentEvent>.intoTakes(): List<MomentTake> {
    val takes = ArrayList<MutableList<MomentEvent>>()
    for (event in sortedBy { it.startEpochSeconds }) {
        val open = takes.lastOrNull { it.first().cameraName == event.cameraName }
        if (open != null && event.overlaps(open)) open += event else takes += mutableListOf(event)
    }
    return takes.map { MomentTake(it) }.sortedBy { it.events.first().startEpochSeconds }
}

/** Starts strictly before the latest end in [take], or while any of it is still in progress: one ending as the next starts shares no footage. */
private fun MomentEvent.overlaps(take: List<MomentEvent>): Boolean {
    if (take.any { it.isInProgress }) return true
    return startEpochSeconds < take.maxOf { it.endEpochSeconds ?: it.startEpochSeconds }
}

/**
 * The feed's detections as visits, newest first by each visit's latest detection. Walks
 * oldest-first: a household car joins the most recent stretch of the same car still within
 * [MomentVisits.ROUTINE_GAP_SECONDS]; anything else joins the most recent visit on its camera with
 * its label that it follows within [MomentVisits.VISIT_GAP_SECONDS] — unless both carry different
 * names, because Andrew and Sarah crossing the yard a minute apart are two people. A person who
 * joins nothing on their own camera then joins the most recent person visit on a camera [links]
 * ties to theirs that they follow within [MomentVisits.CROSS_CAMERA_GAP_SECONDS], names likewise
 * (the relay's rule, so a visit told as one notification is one card). A visit seen on a camera
 * is that camera's from then on: the walk back to the yard continues it by the ordinary gap.
 * Whatever joins nothing starts an entry of its own.
 *
 * Run it after the category and camera filters, so the gap is judged between the detections the
 * reader actually sees, and before the "unfamiliar only" one ([MomentVisit.isFamiliar]), so that
 * a stranger's visit isn't split around the clip in which Frigate happened to recognise them.
 */
fun List<MomentEvent>.groupIntoVisits(links: CameraLinks = CameraLinks.NONE): List<MomentVisit> {
    val routines = ArrayList<MutableList<MomentEvent>>()
    val visits = ArrayList<MutableList<MomentEvent>>()
    for (event in sortedBy { it.startEpochSeconds }) {
        if (event.isHouseholdCar) {
            val car = event.subLabel?.lowercase()
            val open = routines.lastOrNull { run ->
                run.last().subLabel?.lowercase() == car && event.follows(run, MomentVisits.ROUTINE_GAP_SECONDS)
            }
            if (open != null) open += event else routines += mutableListOf(event)
            continue
        }
        val open = visits.lastOrNull { event.continuesOnItsCamera(it) }
            ?: visits.takeIf { event.isPerson }?.lastOrNull { event.walksOnFrom(it, links) }
        if (open != null) open += event else visits += mutableListOf(event)
    }
    return (
        routines.map { MomentVisit(if (it.size > 1) VisitKind.ROUTINE else VisitKind.SINGLE, it) } +
            visits.map { MomentVisit(if (it.intoTakes().size > 1) VisitKind.VISIT else VisitKind.SINGLE, it) }
        ).sortedByDescending { it.latestStartEpochSeconds }
}

/** More of [run] on a camera it was already seen on: the same label, within the ordinary gap, names alike. */
private fun MomentEvent.continuesOnItsCamera(run: List<MomentEvent>): Boolean =
    run.any { it.cameraName == cameraName } &&
        run.first().label.equals(label, ignoreCase = true) &&
        follows(run, MomentVisits.VISIT_GAP_SECONDS) &&
        namedAlike(run)

/** A person walking on from [run], a person's visit on a camera [links] ties to this one, within the cross-camera gap, names alike. */
private fun MomentEvent.walksOnFrom(run: List<MomentEvent>, links: CameraLinks): Boolean =
    run.first().isPerson &&
        run.any { links.linked(it.cameraName, cameraName) } &&
        follows(run, MomentVisits.CROSS_CAMERA_GAP_SECONDS) &&
        namedAlike(run)

/** Frigate's `person` label: the only kind that links across cameras. */
private val MomentEvent.isPerson: Boolean get() = label.equals("person", ignoreCase = true)

/** Starts within [gapSeconds] of the latest end in [run]; a detection in [run] still in progress counts as ongoing. */
private fun MomentEvent.follows(run: List<MomentEvent>, gapSeconds: Double): Boolean {
    if (run.any { it.isInProgress }) return true
    val end = run.maxOf { it.endEpochSeconds ?: it.startEpochSeconds }
    return startEpochSeconds - end <= gapSeconds
}

/** An unnamed detection fits any visit; a named one only a visit with no name yet or the same one. */
private fun MomentEvent.namedAlike(run: List<MomentEvent>): Boolean {
    if (!isFamiliar) return true
    return run.none { it.isFamiliar && !it.subLabel.equals(subLabel, ignoreCase = true) }
}

/**
 * How a folded entry reads. A single detection reads exactly as it does on its own. A visit is
 * titled like its best-named detection, placed where it ended up, and timed as a range
 * ("6:55–6:56 PM") with a count of its clips — its takes. A [VisitKind.SINGLE] of several
 * overlapping detections reads the same way with no count, since there is only the one to play.
 * A routine stretch says what the car did rather than where: "Andrew's Tesla came and went 6×".
 * A person's visit across linked cameras is placed by its cameras in the order it reached them,
 * "Front Yard → Front Door", and titled by where it ended up.
 */
fun MomentVisit.present(today: LocalDate, timeZone: TimeZone = TimeZone.currentSystemDefault()): MomentPresentation {
    val leadPresentation = lead.present(today, timeZone)
    if (events.size == 1) return leadPresentation

    val subject = subLabel?.let { subLabelDisplayName(it).asUiText() } ?: labelName(lead.label)
    val range = clockRangeLabel(startEpochSeconds, endEpochSeconds, timeZone)
    return when (kind) {
        VisitKind.ROUTINE -> {
            val cameras = events.map { it.cameraDisplayName }.distinct().map { it.asUiText() }
            leadPresentation.copy(
                title = UiText.plural(Res.plurals.moments_title_came_and_went, events.size, subject, events.size),
                timeLabel = range,
                durationLabel = null,
                locationLabel = UiText.Joined(cameras, UiText.of(Res.string.common_list_separator)),
                sightingsLabel = null,
                clipCountLabel = UiText.plural(Res.plurals.moments_sighting_count, events.size),
            )
        }

        else -> {
            val zones = events.flatMap { it.zones }.filter { it.isNotBlank() }
            val acrossCameras = cameras.size > 1
            // Across cameras, where it ended up is the latest camera's zone: never the yard's lawn under the door's name.
            val place = if (acrossCameras) events.last().zones.lastOrNull { it.isNotBlank() } else zones.lastOrNull()
            leadPresentation.copy(
                title = detectionTitle(subject, place),
                timeLabel = range,
                locationLabel = if (acrossCameras) camerasLabel(cameras) else locationLabel(lead.cameraDisplayName, zones.distinct()),
                sightingsLabel = null,
                clipCountLabel = if (kind == VisitKind.VISIT) UiText.plural(Res.plurals.moments_clip_count, takes.size) else null,
            )
        }
    }
}

/** "Front Yard → Front Door": [cameras] (Frigate's names) as the app calls them, in order. */
fun camerasLabel(cameras: List<String>): UiText =
    UiText.Joined(cameras.map { cameraDisplayName(it).asUiText() }, UiText.of(Res.string.moments_cameras_separator))

/**
 * "6:55–6:56 PM", "11:58 AM–12:04 PM", "6:55 PM" when both ends fall in the same minute, and
 * "Since 6:55 PM" while the last detection is still going.
 */
internal fun clockRangeLabel(startEpochSeconds: Double, endEpochSeconds: Double?, timeZone: TimeZone): UiText {
    val start = clockLabel(startEpochSeconds, timeZone)
    if (endEpochSeconds == null) return UiText.of(Res.string.moments_since, start)
    val end = clockLabel(endEpochSeconds, timeZone)
    if (start == end) return start.asUiText()
    val startMeridiem = start.takeLast(2)
    return (if (startMeridiem == end.takeLast(2)) "${start.dropLast(3)}–$end" else "$start–$end").asUiText()
}
