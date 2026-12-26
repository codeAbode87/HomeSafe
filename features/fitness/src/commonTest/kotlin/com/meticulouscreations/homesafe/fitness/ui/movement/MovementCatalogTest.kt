package com.meticulouscreations.homesafe.fitness.ui.movement

import com.meticulouscreations.homesafe.fitness.domain.FigureModel
import com.meticulouscreations.homesafe.fitness.domain.FigureStyle
import com.meticulouscreations.homesafe.fitness.domain.MovementKind
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class MovementCatalogTest {

    @Test
    fun everyKindOfMovementHasARigFigureWithMusclesAtWorkAndSomeToName() {
        for (kind in MovementKind.entries) {
            val movement = MovementCatalog.rig(kind)
            assertTrue(movement.work().isNotEmpty(), "$kind is performed by $movement, which works nothing")
            assertTrue(MovementCatalog.named(movement).isNotEmpty(), "$kind is performed by $movement, which has no head to call out")
        }
    }

    @Test
    fun aKindTheRigHasUnderItsOwnNameIsPerformedByThatAndNotByAStandIn() {
        for (kind in MovementKind.entries) {
            val own = Movement.entries.firstOrNull { it.name == kind.name } ?: continue
            assertEquals(own, MovementCatalog.rig(kind), "$kind")
        }
        // The four the rig began with.
        assertEquals(Movement.SQUAT, MovementCatalog.rig(MovementKind.SQUAT))
        assertEquals(Movement.INCLINE_PRESS, MovementCatalog.rig(MovementKind.INCLINE_PRESS))
        assertEquals(Movement.LAT_PULLDOWN, MovementCatalog.rig(MovementKind.LAT_PULLDOWN))
        assertEquals(Movement.LATERAL_RAISE, MovementCatalog.rig(MovementKind.LATERAL_RAISE))
    }

    @Test
    fun theLungePivotsOnTheRearToesAndKeepsTheFrontFootFlat() {
        val movement = MovementCatalog.rig(MovementKind.LUNGE)
        assertEquals(Movement.LUNGE, movement)
        fun Figure.foot(group: Group) = bones.single { it.group == group && it.kind == BoneKind.FOOT }

        val start = movement.figure(0f)
        val front = start.foot(Group.LEG)
        val rear = start.foot(Group.FAR_LEG)
        assertTrue(rear.b.x < front.a.x)
        for (frame in 1 until SHEET_FRAMES) {
            val figure = movement.figure(frame.toFloat() / (SHEET_FRAMES - 1))
            val planted = figure.foot(Group.LEG)
            val pivot = figure.foot(Group.FAR_LEG)
            assertTrue((planted.a - front.a).getDistance() < 1e-5f)
            assertTrue((planted.b - front.b).getDistance() < 1e-5f)
            assertEquals(rear.b, pivot.b)
            assertEquals((rear.b - rear.a).getDistance(), (pivot.b - pivot.a).getDistance(), 1e-5f)
            assertTrue(pivot.a.y > rear.a.y)
        }
    }

    @Test
    fun theStoneFigureIsTheRigsMarbleAndEverythingElseItDrawsIsTheForgedStudy() {
        assertEquals(MovementStyle.MARBLE, MovementCatalog.rigStyle(FigureStyle.STONE))
        assertEquals(MovementStyle.FORGE, MovementCatalog.rigStyle(FigureStyle.FORGED))
        // Where a movement's rendered frames can't be had, the forged study stands in for them.
        assertEquals(MovementStyle.FORGE, MovementCatalog.rigStyle(FigureStyle.TRUE_3D))
    }

    @Test
    fun aKindsFramesAreKeptUnderItsNameInSmallLetters() {
        assertEquals("files/movement/squat/male", MovementCatalog.folder(MovementKind.SQUAT, FigureModel.MALE))
        assertEquals("files/movement/bench_press/female", MovementCatalog.folder(MovementKind.BENCH_PRESS, FigureModel.FEMALE))
    }

    @Test
    fun anchorsAreReadFrameByFrameWithTheirSideAndRole() {
        val frames = MovementAnchors.parse(
            """[[{"head":"VASTUS_LATERALIS","side":"l","role":"prime","x":0.654,"y":0.615},{"head":"SOLEUS","side":"r","role":"synergist","x":0.405,"y":0.793}],""" +
                """[{"head":"ERECTOR_SPINAE","side":"r","role":"stabilizer","x":0.487,"y":0.52}]]""",
        )

        assertEquals(listOf(2, 1), frames.map { it.size })
        val first = frames[0][0]
        assertEquals(HeadId.VASTUS_LATERALIS, first.head)
        assertEquals(false, first.right)
        assertEquals(PRIME_MOVER, first.role)
        assertEquals(0.654f, first.x)
        assertEquals(0.615f, first.y)
        assertEquals(true, frames[0][1].right)
        assertEquals(SYNERGIST, frames[0][1].role)
        assertEquals(STABILIZER, frames[1][0].role)
    }

    @Test
    fun aHeadOrARoleTheAppDoesNotKnowIsLeftOutAndTheRestStillRead() {
        val frames = MovementAnchors.parse(
            """[[{"head":"PLATYSMA","side":"l","role":"prime","x":0.5,"y":0.2},{"head":"SOLEUS","side":"l","role":"antagonist","x":0.5,"y":0.8},""" +
                """{"head":"SOLEUS","side":"l","role":"synergist","x":0.5,"y":0.8,"depth":0.3}]]""",
        )

        assertEquals(listOf(HeadId.SOLEUS), frames.single().map { it.head })
    }

    @Test
    fun aMuscleHiddenAtMidRepKeepsItsLabelAndUsesOnlyVisibleTargets() {
        val left = FrameAnchor(HeadId.GRACILIS, false, PRIME_MOVER, 0.6f, 0.5f)
        val right = FrameAnchor(HeadId.GRACILIS, true, PRIME_MOVER, 0.4f, 0.5f)
        val frames = listOf(listOf(left), emptyList(), listOf(right))
        assertEquals(listOf(left, right), referenceAnchors(frames))
        assertEquals(right, frames.last().visibleAnchor(left.head, left.right))
        assertEquals(null, frames[1].visibleAnchor(left.head, left.right))
        assertEquals(null, frames.last().visibleAnchor(HeadId.SOLEUS, right.right))
    }

    @Test
    fun connectorsFadeAtOcclusionsAndNeverSweepAcrossTheBody() {
        val left = FrameAnchor(HeadId.GRACILIS, false, PRIME_MOVER, 0.6f, 0.5f)
        val right = FrameAnchor(HeadId.GRACILIS, true, PRIME_MOVER, 0.4f, 0.5f)
        fun targets(first: FrameAnchor?, second: FrameAnchor?, blend: Float = 0.5f) = buildList {
            blendAnchors(first, second, blend) { x, _, alpha -> add(x to alpha) }
        }

        assertEquals(emptyList(), targets(null, null))
        assertEquals(listOf(0.6f to 0.5f), targets(left, null, 0.25f))
        assertEquals(listOf(0.4f to 0.5f), targets(null, right, 0.75f))
        assertEquals(emptyList(), targets(left, right))
        assertEquals(listOf(0.4f to 0.5f), targets(left, right, 0.75f))
        assertEquals(emptyList(), targets(left, null, 0.75f))
        assertEquals(listOf(0.6f to 1f), targets(left, left))
    }

    @Test
    fun everyHeadHasANameOfItsOwn() {
        assertEquals(HeadId.entries.size, HeadId.entries.map { it.label }.toSet().size)
    }
}
