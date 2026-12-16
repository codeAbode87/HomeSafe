package com.meticulouscreations.homesafe.ui.screens

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.v2.runComposeUiTest
import com.meticulouscreations.homesafe.domain.model.CarFix
import com.meticulouscreations.homesafe.domain.model.CarLive
import com.meticulouscreations.homesafe.domain.model.HouseholdCar
import com.meticulouscreations.homesafe.ui.preview.FrigatePreview
import kotlin.test.Test
import kotlin.test.assertFalse
import kotlin.test.assertTrue

@OptIn(ExperimentalTestApi::class)
class CarStreetTest {
    private val fix = CarFix(40.0, -89.0, 359f, 1_000L, moving = true, home = false)
    private val live = CarLive(
        connected = true, heardEpochSeconds = 1_050L, batteryPercent = 70, rangeMiles = null,
        charging = null, minutesToFull = null, locked = null, sentry = null,
        destination = "Hardware Store", minutesToArrival = null, insideCelsius = null,
    )
    private val car = HouseholdCar("sarahs_car", "Sarah", fix, parked = null, asleep = false, live = live)

    @Test
    fun motionNeedsBothAFreshFixAndAFreshStream() {
        assertTrue(car.drivingNow(1_300))
        assertFalse(car.drivingNow(1_301))
        assertFalse(car.copy(asleep = true).drivingNow(1_100))
        assertFalse(car.copy(live = null).drivingNow(1_100))
        assertFalse(car.copy(live = live.copy(connected = false)).drivingNow(1_100))
        assertFalse(car.copy(live = live.copy(heardEpochSeconds = 700L)).drivingNow(1_100))
        assertFalse(car.copy(lastSeen = fix.copy(moving = false)).drivingNow(1_100))
    }

    @Test
    fun aDriveOpensOnTheStreetAndTheCameraChoiceSurvivesAnUpdate() = runComposeUiTest {
        var now by mutableLongStateOf(1_100L)
        var closed = false
        setContent {
            // Exercise both cameras in the headless test runner. :car3d exercises live GL.
            CompositionLocalProvider(LocalInspectionMode provides true) {
                FrigatePreview { CarModelPage(car, now, onClose = { closed = true }, modifier = Modifier.fillMaxSize()) }
            }
        }
        onNodeWithTag("cars_model_street").assertIsDisplayed()
        onNodeWithText("Hardware Store", substring = true).assertIsDisplayed()
        onNodeWithText("3D studio").performClick()
        onNodeWithTag("cars_model_viewer").assertIsDisplayed()
        now = 1_400L
        onNodeWithTag("cars_model_viewer").assertIsDisplayed()
        onNodeWithText("Street").performClick()
        onNodeWithText("Hardware Store", substring = true).assertDoesNotExist()
        onNodeWithTag("cars_model_back").performClick()
        assertTrue(closed)
    }
}
