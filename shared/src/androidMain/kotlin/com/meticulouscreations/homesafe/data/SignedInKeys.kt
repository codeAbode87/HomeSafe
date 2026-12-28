package com.meticulouscreations.homesafe.data

import com.meticulouscreations.homesafe.vault.HouseholdKeys

/**
 * The household's keys as the signed-in app holds them, for an Activity or worker in the same
 * process that has no graph of its own (the GitHub screen). The keys stay where they were: in the
 * vault's memory, never on the phone. With the app closed or signed out there are none.
 */
object SignedInKeys {
    @Volatile private var source: (() -> HouseholdKeys)? = null

    fun install(source: () -> HouseholdKeys) {
        this.source = source
    }

    /** Forgets [source], unless a newer launch has already put its own in place. */
    fun clear(source: () -> HouseholdKeys) {
        if (this.source === source) this.source = null
    }

    fun current(name: String): String? = source?.invoke()?.current(name)
}
