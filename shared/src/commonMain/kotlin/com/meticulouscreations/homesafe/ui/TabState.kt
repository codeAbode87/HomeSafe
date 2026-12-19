package com.meticulouscreations.homesafe.ui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.SaveableStateHolder
import androidx.compose.runtime.saveable.rememberSaveableStateHolder

/**
 * Keeps what a tab had typed, picked and scrolled to while a page opened from it covers it, for an
 * app whose pages and tabs share one `AnimatedContent`, which forgets whichever isn't showing. Draw
 * each tab in a `SaveableStateProvider` under its name. Picking another [tab] forgets the one left,
 * so it comes back afresh, a half-filled form on it included.
 */
@Composable
fun rememberTabStateHolder(tab: Enum<*>): SaveableStateHolder {
    val holder = rememberSaveableStateHolder()
    val last = remember { arrayOf(tab) }
    SideEffect {
        if (last[0] != tab) {
            holder.removeState(last[0].name)
            last[0] = tab
        }
    }
    return holder
}
