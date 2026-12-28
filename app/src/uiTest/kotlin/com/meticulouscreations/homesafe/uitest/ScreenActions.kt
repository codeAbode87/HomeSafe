package com.meticulouscreations.homesafe.uitest

import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.ComposeUiTest
import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.SemanticsNodeInteraction
import androidx.compose.ui.test.performSemanticsAction

/** Advance past page transitions without waiting for continuously animated backgrounds to idle. */
@OptIn(ExperimentalTestApi::class)
internal fun ComposeUiTest.settleScreen() = mainClock.advanceTimeBy(600, ignoreFrameDuration = true)

/** Invoke the accessible action even when the test surface extends beyond the host window. */
@OptIn(ExperimentalTestApi::class)
internal fun ComposeUiTest.tapAndSettle(node: SemanticsNodeInteraction) {
    node.performSemanticsAction(SemanticsActions.OnClick)
    settleScreen()
}
