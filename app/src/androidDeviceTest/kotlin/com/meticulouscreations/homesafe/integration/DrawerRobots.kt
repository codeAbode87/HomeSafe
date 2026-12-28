package com.meticulouscreations.homesafe.integration

import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.test.performTextReplacement
import kotlin.time.Duration.Companion.milliseconds

internal fun runRelayJourney(block: AppJourney.() -> Unit) = runAppJourney(withRelay = true, block = block)

internal fun AppJourney.awaitRelay(method: String, path: String, bodyPart: String = "") {
    val relay = checkNotNull(server.relay)
    awaitUntil("$method $path containing $bodyPart") {
        relay.requests.any { it.method == method && it.path == path && bodyPart in it.body }
    }
}

internal fun AppJourney.tapTag(tag: String) = tap(hasTestTag(tag))

internal fun AppJourney.pressTag(tag: String) {
    scrollIntoView(hasTestTag(tag))
    // A floating tab bar can still overlap a scrolled control.
    awaitSingle(hasTestTag(tag)).performSemanticsAction(SemanticsActions.OnClick)
    settle(500.milliseconds)
    snapshot("after press on $tag")
}

internal fun AppJourney.pressCopy(label: String) {
    scrollIntoView(hasText(label))
    tapText(label)
}

internal fun AppJourney.replaceField(tag: String, value: String) {
    scrollIntoView(hasTestTag(tag))
    awaitSingle(hasTestTag(tag)).performTextReplacement(value)
    settle()
}

internal fun AppJourney.openDrawerApp(app: String) {
    tapTag("shell_menu")
    pressTag("drawer_$app")
}
