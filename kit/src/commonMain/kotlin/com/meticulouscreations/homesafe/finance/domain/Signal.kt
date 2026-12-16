package com.meticulouscreations.homesafe.finance.domain

import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.indicator_signal_calm
import homesafe.shared.generated.resources.indicator_signal_danger
import homesafe.shared.generated.resources.indicator_signal_watch
import org.jetbrains.compose.resources.StringResource

/** Calm, worth watching, or flashing red. */
enum class Signal(val label: StringResource) {
    CALM(Res.string.indicator_signal_calm),
    WATCH(Res.string.indicator_signal_watch),
    DANGER(Res.string.indicator_signal_danger),
}
