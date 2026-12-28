package com.meticulouscreations.homesafe.data

import androidx.room3.ColumnInfo
import androidx.room3.Entity
import androidx.room3.PrimaryKey

/** A singleton row (always [id] = 0) holding the user's alert preferences. */
@Entity
data class SettingsEntity(
    @PrimaryKey val id: Int = 0,
    val pushNotificationsEnabled: Boolean,
    /** Added in schema 7; the default keeps existing installs alerting for everyone until they choose otherwise. */
    @ColumnInfo(defaultValue = "0") val quietFamiliarPeople: Boolean = false,
    /**
     * Added in schema 13: quiet hours (off, with the 10 PM to 7 AM window ready for when it's
     * switched on) and "only when everyone's away" (off). The defaults change nothing for an
     * existing install.
     */
    @ColumnInfo(defaultValue = "0") val quietHoursEnabled: Boolean = false,
    @ColumnInfo(defaultValue = "1320") val quietHoursStartMinute: Int = 22 * 60,
    @ColumnInfo(defaultValue = "420") val quietHoursEndMinute: Int = 7 * 60,
    @ColumnInfo(defaultValue = "0") val onlyWhenAway: Boolean = false,
)

/**
 * A singleton row (always [id] = 0): who this install is to the push relay. Added in schema 9.
 * [deviceId] is minted once and never changes; [secret] is what the relay handed back at
 * registration and lets this install report its own presence from a background wake that has no
 * Frigate session. The home fields cache the household's home so the geofence can be re-armed
 * after a reboot without asking the relay.
 */
@Entity
data class DeviceIdentityEntity(
    @PrimaryKey val id: Int = 0,
    val deviceId: String,
    val secret: String? = null,
    val homeLatitude: Double? = null,
    val homeLongitude: Double? = null,
    val homeRadiusMeters: Double? = null,
)

/**
 * Which categories notify for one place on one camera. [zone] is the Frigate zone name, or
 * [NO_ZONE] for detections outside every zone on that camera. Places without a row use the
 * app's defaults, so a zone drawn after the fact starts out alerting like any other.
 */
@Entity(primaryKeys = ["camera", "zone"])
data class AlertZoneRuleEntity(
    val camera: String,
    val zone: String,
    val notifyPeople: Boolean,
    val notifyVehicles: Boolean,
    val notifyAnimals: Boolean,
) {
    companion object {
        /** SQLite can't key on NULL, so "no zone" is the empty string. */
        const val NO_ZONE = ""
    }
}

/**
 * A singleton row (always [id] = 0) holding the detail player's preferences. Added in schema 8;
 * a missing row means the defaults (see `PlaybackPreferences.DEFAULT`).
 */
@Entity
data class PlaybackPreferencesEntity(
    @PrimaryKey val id: Int = 0,
    /** A `StreamQuality` name. Stored as text so an unknown value degrades to the default instead of failing to read. */
    val quality: String,
    val soundOn: Boolean,
    /** A `VideoFit` name: how the Nest cameras' pictures sit in their boxes. Added in schema 25. */
    @ColumnInfo(defaultValue = "Fit") val nestFit: String = "Fit",
)

/**
 * A singleton row (always [id] = 0) holding how the finance charts look and feel. Added in schema
 * 14; a missing row means the defaults (see `ChartStyle.DEFAULT`). Each field is an enum's name,
 * stored as text so a value this build doesn't know degrades to the default instead of failing.
 */
@Entity
data class ChartPreferencesEntity(
    @PrimaryKey val id: Int = 0,
    val shader: String,
    val sharpness: String,
    val haptics: String,
)

/**
 * A symbol the finance app follows on its own, beside the budget sheet's tickers: added from the
 * Markets tab's search, or holding a position entered against one of the sheet's. Added in
 * schema 15. [kind] is an `InstrumentKind` name, as text so an unknown one degrades to a guess.
 */
@Entity
data class WatchedSymbolEntity(
    @PrimaryKey val symbol: String,
    val name: String,
    val kind: String,
    val addedAtEpochSeconds: Long,
    /** Shares held, when a position has been entered; null when only watching. */
    val shares: Double? = null,
    val costPerShare: Double? = null,
)

/**
 * A singleton row (always [id] = 0) holding the finance app's preferences. Added in schema 16; a
 * missing row means the defaults.
 */
@Entity
data class FinancePreferencesEntity(
    @PrimaryKey val id: Int = 0,
    /** An `EconomyTone` name (`EconomyTone.DEFAULT`). Stored as text so an unknown value degrades to the default instead of failing to read. */
    val economyTone: String = "STRAIGHT",
    /**
     * What the drawer's Finance card shows: `FinanceDrawerItem` names, comma-separated
     * (`FinanceDrawerItem.DEFAULT_STORED`). Added in schema 24, a row from before it taking the card it had.
     */
    @ColumnInfo(defaultValue = "SP500,NET_WORTH")
    val drawerItems: String = "SP500,NET_WORTH",
)
