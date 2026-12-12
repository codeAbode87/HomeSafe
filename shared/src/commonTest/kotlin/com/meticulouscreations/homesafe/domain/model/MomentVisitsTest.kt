package com.meticulouscreations.homesafe.domain.model

import com.meticulouscreations.homesafe.text.UiText
import com.meticulouscreations.homesafe.text.asUiText
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.moments_since
import kotlinx.datetime.LocalDate
import kotlinx.datetime.TimeZone
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * Shapes taken from the Moments tab on 2026-09-22: five clips of one person in the backyard
 * between 6:55 and 6:56 PM, and Andrew's Tesla filed eight times between 5:51 and 6:30 PM.
 */
class MomentVisitsTest {

    private val day = LocalDate(2026, 9, 22)
    private val utc = TimeZone.UTC

    private fun at(hour: Int, minute: Int, second: Int = 0): Double = day.toEpochDays() * 86_400.0 + hour * 3_600 + minute * 60 + second

    private fun event(
        id: String,
        start: Double,
        end: Double? = start + 12,
        label: String = "person",
        camera: String = "backyard",
        subLabel: String? = null,
        subLabelScore: Double? = null,
        zones: List<String> = emptyList(),
        hasClip: Boolean = true,
    ) = MomentEvent(
        id = id, cameraName = camera, label = label, subLabel = subLabel,
        startEpochSeconds = start, endEpochSeconds = end, topScore = 0.8, hasClip = hasClip, hasSnapshot = false,
        zones = zones, subLabelScore = subLabelScore,
    )

    /** The backyard at dusk: five person clips seconds apart, as Frigate lost and re-found them. */
    private val backyard = listOf(
        event("p1", at(18, 55, 2)),
        event("p2", at(18, 55, 20)),
        event("p3", at(18, 55, 41)),
        event("p4", at(18, 56, 0)),
        event("p5", at(18, 56, 25)),
    )

    @Test
    fun clipsOfOnePersonOnOneCameraSecondsApartAreOneVisit() {
        val visits = backyard.shuffled().groupIntoVisits()
        assertEquals(1, visits.size)
        val visit = visits.single()
        assertEquals(VisitKind.VISIT, visit.kind)
        assertEquals(listOf("p1", "p2", "p3", "p4", "p5"), visit.events.map { it.id }, "oldest first")
        assertEquals("p1", visit.key)
        assertEquals("p1", visit.lead.id, "a tap plays how the visit started")
    }

    @Test
    fun aVisitReadsAsOneCardWithItsSpanAndClipCount() {
        val p = backyard.groupIntoVisits().single().present(day, utc)
        assertEquals(MomentTexts.detected(MomentTexts.person), p.title)
        assertEquals("6:55–6:56 PM".asUiText(), p.timeLabel)
        assertEquals(MomentTexts.location("Backyard"), p.locationLabel)
        assertEquals(MomentTexts.clips(5), p.clipCountLabel)
        assertEquals(MomentTexts.person, p.badgeLabel)
    }

    @Test
    fun aGapLongerThanTheVisitGapStartsANewVisit() {
        val later = event("p6", at(18, 56, 37) + MomentVisits.VISIT_GAP_SECONDS + 1)
        val visits = (backyard + later).groupIntoVisits()
        assertEquals(listOf(listOf("p6"), listOf("p1", "p2", "p3", "p4", "p5")), visits.map { v -> v.events.map { it.id } }, "newest first")
        assertEquals(VisitKind.SINGLE, visits.first().kind)
    }

    @Test
    fun theGapIsMeasuredFromTheEndOfTheLastClip() {
        // A long clip followed by one starting 2 min after it ended but 10 min after it started.
        val long = event("long", at(10, 0), end = at(10, 8))
        val next = event("next", at(10, 10))
        assertEquals(1, listOf(long, next).groupIntoVisits().size)
    }

    @Test
    fun aClipStillInProgressKeepsItsVisitOpen() {
        val live = event("live", at(10, 0), end = null)
        val next = event("next", at(10, 30))
        val visit = listOf(live, next).groupIntoVisits().single()
        assertNull(visit.endEpochSeconds)
        assertEquals(UiText.of(Res.string.moments_since, "10:00 AM"), visit.present(day, utc).timeLabel)
    }

    /**
     * The Front Yard at 7:55 PM on 2026-09-26: two people crossing the lawn together, one of them
     * lost and re-found, came out as "3 clips" that all played the same footage.
     */
    private val frontLawn = listOf(
        event("a", at(19, 55, 2), end = at(19, 55, 24), camera = "front_yard", zones = listOf("lawn")),
        event("b", at(19, 55, 6), end = at(19, 55, 19), camera = "front_yard", zones = listOf("driveway")),
        event("c", at(19, 55, 12), end = at(19, 55, 19), camera = "front_yard", zones = listOf("lawn")),
    )

    @Test
    fun detectionsWhoseSpansOverlapAreOneTakeAndReadAsOneCard() {
        val visit = frontLawn.shuffled().groupIntoVisits().single()
        assertEquals(VisitKind.SINGLE, visit.kind, "the same footage three times over is one moment")
        assertEquals(listOf(listOf("a", "b", "c")), visit.takes.map { t -> t.events.map { it.id } })
        assertEquals("a", visit.key)
        assertEquals("a", visit.lead.id, "the clip that covers the take plays")
        val p = visit.present(day, utc)
        assertNull(p.clipCountLabel, "nothing to open onto")
        assertEquals(MomentTexts.onThe(MomentTexts.person, "lawn"), p.title)
        assertEquals("7:55 PM".asUiText(), p.timeLabel)
        assertEquals("0:22", p.durationLabel)
        assertEquals(MomentTexts.location("Front Yard", "Lawn", "Driveway"), p.locationLabel)
    }

    @Test
    fun aVisitCountsItsTakesAndEachPlaysTheClipCoveringMostOfIt() {
        val later = listOf(
            event("d", at(19, 56, 0), end = at(19, 56, 5), camera = "front_yard"),
            event("e", at(19, 56, 3), end = at(19, 56, 40), camera = "front_yard"),
        )
        val visit = (frontLawn + later).groupIntoVisits().single()
        assertEquals(VisitKind.VISIT, visit.kind)
        assertEquals(listOf("a", "e"), visit.takes.map { it.lead.id }, "the longer clip, even when it started second")
        assertEquals("a", visit.lead.id)
        assertEquals(MomentTexts.clips(2), visit.present(day, utc).clipCountLabel)
    }

    @Test
    fun aClipStillInProgressLeadsItsTake() {
        val take = listOf(event("done", at(9, 0), end = at(9, 0, 40)), event("live", at(9, 0, 10), end = null)).intoTakes().single()
        assertEquals("live", take.lead.id)
    }

    @Test
    fun detectionsThatOnlyTouchEndToStartAreSeparateTakes() {
        val takes = listOf(event("x", at(9, 0), end = at(9, 0, 10)), event("y", at(9, 0, 10))).intoTakes()
        assertEquals(listOf("x", "y"), takes.map { it.lead.id })
    }

    @Test
    fun otherCamerasAndOtherLabelsAreOtherVisits() {
        val visits = listOf(
            event("a", at(9, 0)),
            event("b", at(9, 0, 30), camera = "front_door"),
            event("c", at(9, 1), label = "dog"),
            event("d", at(9, 1, 30)),
        ).groupIntoVisits()
        val byKey = visits.associate { it.key to it.events.map { e -> e.id } }
        assertEquals(mapOf("a" to listOf("a", "d"), "b" to listOf("b"), "c" to listOf("c")), byKey, "a dog between two person clips doesn't split the person's visit")
    }

    @Test
    fun twoDifferentPeopleAreNotOneVisitButANameJoinsAnAnonymousOne() {
        val visits = listOf(
            event("anon", at(9, 0)),
            event("andrew", at(9, 0, 30), subLabel = "andrew"),
            event("sarah", at(9, 1), subLabel = "sarah"),
        ).groupIntoVisits()
        assertEquals(setOf(listOf("anon", "andrew"), listOf("sarah")), visits.map { v -> v.events.map { it.id } }.toSet())
        val andrews = visits.first { it.key == "anon" }
        assertEquals("andrew", andrews.subLabel)
        assertEquals(MomentTexts.detected(MomentTexts.named("Andrew")), andrews.present(day, utc).title, "the visit is titled by whoever was recognised in it")
    }

    @Test
    fun aVisitIsPlacedWhereItEndedUp() {
        val visit = listOf(
            event("a", at(9, 0), zones = listOf("lawn")),
            event("b", at(9, 1), zones = listOf("sidewalk")),
        ).groupIntoVisits().single()
        val p = visit.present(day, utc)
        assertEquals(MomentTexts.onThe(MomentTexts.person, "sidewalk"), p.title)
        assertEquals(MomentTexts.location("Backyard", "Lawn", "Sidewalk"), p.locationLabel)
    }

    @Test
    fun theLeadIsTheFirstClipThatCanPlay() {
        val visit = listOf(event("noclip", at(9, 0), hasClip = false), event("clip", at(9, 1))).groupIntoVisits().single()
        assertEquals("noclip", visit.key)
        assertEquals("clip", visit.lead.id)
    }

    /** Andrew's Tesla between 5:51 and 6:30 PM, on two cameras, as the classifier named it. */
    private val tesla = listOf(
        at(17, 51),
        at(17, 58),
        at(18, 4),
        at(18, 11),
        at(18, 17),
        at(18, 22),
        at(18, 27),
        at(18, 30),
    ).mapIndexed { i, start ->
        event("t$i", start, label = "car", camera = if (i % 2 == 0) "front_yard" else "hikvision_2", subLabel = "andrews_tesla", subLabelScore = 0.9)
    }

    @Test
    fun aHouseholdCarsComingsAndGoingsFoldIntoOneRoutine() {
        val visits = tesla.groupIntoVisits()
        val routine = visits.single()
        assertEquals(VisitKind.ROUTINE, routine.kind)
        assertEquals(8, routine.events.size, "across cameras")
        val p = routine.present(day, utc)
        assertEquals(MomentTexts.cameAndWent("Andrew's Tesla", 8), p.title)
        assertEquals("5:51–6:30 PM".asUiText(), p.timeLabel)
        assertEquals(MomentTexts.cameras("Front Yard", "Backyard"), p.locationLabel)
        assertEquals(MomentTexts.sightings(8), p.clipCountLabel)
    }

    @Test
    fun theRoutineGapSplitsAHouseholdCarsDay() {
        val tonight = event("tonight", at(18, 30) + MomentVisits.ROUTINE_GAP_SECONDS + 60, label = "car", subLabel = "andrews_tesla")
        val visits = (tesla + tonight).groupIntoVisits()
        assertEquals(listOf(VisitKind.SINGLE, VisitKind.ROUTINE), visits.map { it.kind })
    }

    @Test
    fun twoHouseholdCarsAreTwoRoutinesAndAStrangersCarIsNotARoutine() {
        val yaya = listOf(event("y1", at(18, 0), label = "car", subLabel = "yayas_car"), event("y2", at(18, 10), label = "car", subLabel = "yayas_car"))
        val stranger = event("s", at(18, 5), label = "car")
        val visits = (tesla + yaya + stranger).groupIntoVisits()
        assertEquals(3, visits.size)
        assertEquals(listOf(VisitKind.SINGLE, VisitKind.ROUTINE, VisitKind.ROUTINE), visits.map { it.kind }.sorted())
        assertFalse(visits.single { it.key == "s" }.isFamiliar)
    }

    @Test
    fun theClassifiersRejectCategoryIsNeverAName() {
        val notOurs = event("n", at(18, 0), label = "car", subLabel = "none")
        val slugged = event("n2", at(18, 1), label = "car", subLabel = "not_ours")
        val unknownFace = event("u", at(18, 2), subLabel = "unknown")
        listOf(notOurs, slugged, unknownFace).forEach {
            assertFalse(it.isFamiliar, "${it.subLabel} is not a name")
            assertFalse(it.isHouseholdCar)
        }
        assertEquals(MomentTexts.detected(MomentTexts.car), notOurs.present(day, utc).title)
        assertEquals(MomentTexts.detected(MomentTexts.person), unknownFace.present(day, utc).title)
    }

    @Test
    fun aVisitIsFamiliarWhenAnyOfItsClipsWasRecognised() {
        val visit = listOf(event("a", at(9, 0)), event("b", at(9, 0, 30), subLabel = "andrew")).groupIntoVisits().single()
        assertTrue(visit.isFamiliar)
        assertFalse(backyard.groupIntoVisits().single().isFamiliar)
    }

    @Test
    fun aSingleDetectionReadsExactlyAsItDidBefore() {
        val e = event("solo", at(8, 42), zones = listOf("patio"))
        assertEquals(e.present(day, utc), listOf(e).groupIntoVisits().single().present(day, utc))
    }

    @Test
    fun rangesShareTheirMeridiemAndCollapseWithinAMinute() {
        assertEquals("6:55–6:56 PM".asUiText(), clockRangeLabel(at(18, 55), at(18, 56), utc))
        assertEquals("11:58 AM–12:04 PM".asUiText(), clockRangeLabel(at(11, 58), at(12, 4), utc))
        assertEquals("6:55 PM".asUiText(), clockRangeLabel(at(18, 55, 1), at(18, 55, 40), utc))
        assertEquals(UiText.of(Res.string.moments_since, "6:55 PM"), clockRangeLabel(at(18, 55), null, utc))
    }

    // ---- One person, two cameras ----

    private val yardAndDoor = CameraLinks(listOf(listOf("hikvision_1", "amcrest_1")))

    private fun yard(id: String, start: Double, end: Double? = start + 20, subLabel: String? = null, label: String = "person") =
        event(id, start, end, label = label, camera = "hikvision_1", subLabel = subLabel, zones = listOf("front_lawn"))

    private fun door(id: String, start: Double, end: Double? = start + 30, subLabel: String? = null, label: String = "person") =
        event(id, start, end, label = label, camera = "amcrest_1", subLabel = subLabel, zones = listOf("porch"))

    @Test
    fun aPersonWalkingOnToALinkedCameraIsOneVisitPlayingTheYardThenTheDoor() {
        val walk = listOf(yard("y", at(17, 0, 0)), door("d", at(17, 0, 50)))
        val visit = walk.shuffled().groupIntoVisits(yardAndDoor).single()
        assertEquals(VisitKind.VISIT, visit.kind, "one take on each camera is two clips")
        assertEquals(listOf(listOf("y"), listOf("d")), visit.takes.map { t -> t.events.map { it.id } })
        assertEquals(listOf("hikvision_1", "amcrest_1"), visit.cameras)
        assertEquals("y", visit.lead.id, "a tap plays how it began")
        assertEquals(at(17, 1, 20), visit.endEpochSeconds)
    }

    @Test
    fun unlinkedCamerasStillSplit() {
        val walk = listOf(yard("y", at(17, 0, 0)), door("d", at(17, 0, 50)))
        assertEquals(2, walk.groupIntoVisits().size, "no links: as before")
        assertEquals(2, walk.groupIntoVisits(CameraLinks(listOf(listOf("hikvision_1", "hikvision_2")))).size, "linked to another camera")
    }

    @Test
    fun theLinkLastsNinetySecondsFromTheLatestSighting() {
        val end = at(17, 0, 20)
        val inTime = listOf(yard("y", at(17, 0, 0)), door("d", end + MomentVisits.CROSS_CAMERA_GAP_SECONDS))
        assertEquals(1, inTime.groupIntoVisits(yardAndDoor).size)
        val late = listOf(yard("y", at(17, 0, 0)), door("d", end + MomentVisits.CROSS_CAMERA_GAP_SECONDS + 1))
        assertEquals(2, late.groupIntoVisits(yardAndDoor).size)
        val stillThere = listOf(yard("y", at(17, 0, 0), end = null), door("d", at(17, 10, 0)))
        assertEquals(1, stillThere.groupIntoVisits(yardAndDoor).size, "someone still on the yard holds it open")
    }

    @Test
    fun differentNamesAreDifferentPeopleAndNoNameFitsAnyone() {
        val two = listOf(yard("y", at(17, 0, 0), subLabel = "sarah"), door("d", at(17, 0, 30), subLabel = "andrew"))
        assertEquals(2, two.groupIntoVisits(yardAndDoor).size)
        val one = listOf(yard("y", at(17, 0, 0), subLabel = "sarah"), door("d", at(17, 0, 30)))
        val visit = one.groupIntoVisits(yardAndDoor).single()
        assertEquals("sarah", visit.subLabel)
        assertTrue(visit.isFamiliar)
    }

    @Test
    fun onlyPeopleLinkAcrossCameras() {
        val cars = listOf(yard("y", at(17, 0, 0), label = "car"), door("d", at(17, 0, 30), label = "car"))
        assertEquals(2, cars.groupIntoVisits(yardAndDoor).size)
        val dogAfterPerson = listOf(yard("y", at(17, 0, 0)), door("d", at(17, 0, 30), label = "dog"))
        assertEquals(2, dogAfterPerson.groupIntoVisits(yardAndDoor).size)
    }

    @Test
    fun theWalkBackContinuesTheVisitByTheOrdinaryGap() {
        val walk = listOf(
            yard("y1", at(17, 0, 0)),
            door("d", at(17, 0, 50), end = at(17, 2, 0)),
            // Back on the yard two and a half minutes after the door: past the link's gap, within the visit's own.
            yard("y2", at(17, 4, 30)),
        )
        val visit = walk.groupIntoVisits(yardAndDoor).single()
        assertEquals(listOf("y1", "d", "y2"), visit.takes.map { it.lead.id })
        assertEquals(listOf("hikvision_1", "amcrest_1"), visit.cameras, "in the order it reached them")
    }

    @Test
    fun overlappingDetectionsAreOneTakeOnlyOnOneCamera() {
        // The door picks them up while the yard still has them: the same seconds, on two cameras.
        val walk = listOf(yard("y1", at(17, 0, 0), end = at(17, 0, 40)), door("d", at(17, 0, 30)), yard("y2", at(17, 0, 35), end = at(17, 0, 45)))
        val visit = walk.groupIntoVisits(yardAndDoor).single()
        assertEquals(listOf(listOf("y1", "y2"), listOf("d")), visit.takes.map { t -> t.events.map { it.id } })
    }

    @Test
    fun aVisitAcrossCamerasIsPlacedByItsCamerasAndTitledByWhereItEnded() {
        val p = listOf(yard("y", at(17, 0, 0)), door("d", at(17, 0, 50))).groupIntoVisits(yardAndDoor).single().present(day, utc)
        assertEquals(MomentTexts.walked("Front Yard", "Front Door"), p.locationLabel)
        assertEquals(MomentTexts.inThe(MomentTexts.person, "porch"), p.title)
        assertEquals(MomentTexts.clips(2), p.clipCountLabel)
        assertEquals("5:00–5:01 PM".asUiText(), p.timeLabel)
    }
}
