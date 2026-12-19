package com.meticulouscreations.homesafe.integration

import androidx.compose.ui.test.hasAnyAncestor
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isDialog
import com.meticulouscreations.homesafe.fakefrigate.FakeFrigateState
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse

class RecoveryJourneyTest {

    private fun AppJourney.recover() = state.edit { failures.clear() }

    private fun AppJourney.library(): FaceLibraryRobot {
        signIn.signInAs()
        return FaceLibraryRobot(this).apply {
            open()
            awaitWaiting(1)
        }
    }

    private fun AppJourney.draftMask(): ZonesRobot {
        signIn.signInAs()
        HomeRobot(this).openCamera("front_door", "Front Door")
        CameraRobot(this).openDetectionZones()
        return ZonesRobot(this).apply {
            awaitLoaded("Front Door")
            openLayer("Ignore objects")
            draw("ignore area", 0.55f to 0.35f, 0.8f to 0.35f, 0.8f to 0.55f)
            back()
            awaitText("Save your changes?")
        }
    }

    @Test
    fun correctingARejectedPasswordOpensTheCameraList() = runAppJourney {
        signIn.awaitForm()
        signIn.enter(server.baseUrl, FakeFrigateState.ADMIN.username, "incorrect")
        signIn.connect()
        signIn.awaitError("Login failed")
        signIn.signInAs()
        shell.awaitCameraCard("front_door", "Front Door")
        assertEquals(2, server.requests.count { it.path == "/api/login" })
    }

    @Test
    fun retryAfterAnOutageReusesTheEnteredAccount() = runAppJourney {
        state.edit { failures["/api/login"] = 503 }
        signIn.awaitForm()
        signIn.enter(server.baseUrl, FakeFrigateState.VIEWER.username, FakeFrigateState.VIEWER.password)
        signIn.connect()
        signIn.awaitError("503")
        recover()
        signIn.connect()
        shell.awaitSignedIn()
        SettingsRobot(this).open()
        SettingsRobot(this).showCameras()
        awaitText(SettingsRobot.VIEWER_CAPTION)
    }

    @Test
    fun viewerCanStillReadRecordedActivity() = runAppJourney {
        signIn.signInAs(FakeFrigateState.VIEWER)
        val feed = MomentsRobot(this)
        feed.open()
        feed.awaitMoment("Person in the porch")
        feed.pickCamera("Back Yard")
        feed.awaitMoment("Dog detected")
        feed.awaitNoMoment("Person in the porch")
    }

    @Test
    fun failedFaceDeletionLeavesTheAttemptAvailableForRetry() = runAppJourney {
        val faces = library()
        state.edit { failures["/api/faces/train/delete"] = 500 }
        faces.discardWaitingFace()
        awaitText("Couldn't save", substring = true)
        faces.awaitWaiting(1)
        recover()
        faces.discardWaitingFace()
        faces.awaitWaiting(0)
    }

    @Test
    fun failedFaceCreationDoesNotAddAPerson() = runAppJourney {
        val faces = library()
        state.edit { failures["/api/faces/robin/create"] = 500 }
        faces.addPerson("Robin")
        awaitText("Couldn't add", substring = true)
        assertFalse(state.edit { "robin" in this.faces })
    }

    @Test
    fun aFailedTrainingCanBeRetriedWithoutLosingTheQueue() = runAppJourney {
        signIn.signInAs()
        val model = ClassifierRobot(this)
        model.open()
        model.awaitWaiting(2)
        state.edit { failures["/api/classification/household_cars/train"] = 500 }
        model.train()
        awaitText("Couldn't train", substring = true)
        model.awaitWaiting(2)
        recover()
        model.train()
        awaitUntil("one successful training") { state.edit { classifiers.single().trainings == 1 } }
    }

    @Test
    fun discardingAMaskLeavesTheCameraUnchanged() = runAppJourney {
        draftMask()
        tap(hasText("Discard") and hasAnyAncestor(isDialog()))
        CameraRobot(this).awaitOpen("Front Door")
        assertFalse(server.received { it.path == "/api/config/set" })
    }

    @Test
    fun keepingAnEditPreservesTheDirtyMask() = runAppJourney {
        val editor = draftMask()
        tapText("Keep editing")
        awaitGone(hasText("Save your changes?"))
        editor.back()
        awaitText("Save your changes?")
        assertFalse(server.received { it.path == "/api/config/set" })
    }
}
