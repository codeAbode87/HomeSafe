package com.meticulouscreations.homesafe.data

import androidx.room3.AutoMigration
import androidx.room3.ConstructedBy
import androidx.room3.Database
import androidx.room3.DeleteColumn
import androidx.room3.DeleteTable
import androidx.room3.RoomDatabase
import androidx.room3.RoomDatabaseConstructor
import androidx.room3.migration.AutoMigrationSpec
import com.meticulouscreations.homesafe.PlatformContext

/**
 * 4 -> 5: the Settings tab stopped storing toggles that never did anything (they were placeholders
 * for server features) and gained per-category notification switches. The dropped columns must be
 * named here; the added ones carry defaults on the entity.
 */
@DeleteColumn(tableName = "SettingsEntity", columnName = "autoPurgeOldMedia")
@DeleteColumn(tableName = "SettingsEntity", columnName = "globalMotionDetection")
@DeleteColumn(tableName = "SettingsEntity", columnName = "coralEdgeInference")
@DeleteColumn(tableName = "SettingsEntity", columnName = "faceRecognition")
class SettingsPlaceholdersDropped : AutoMigrationSpec

/**
 * 5 -> 6: the three app-wide category switches became per-zone rules in their own table
 * ([AlertZoneRuleEntity]). Existing choices aren't carried over — the table starts empty, so
 * every place alerts with the defaults until the user picks otherwise.
 */
@DeleteColumn(tableName = "SettingsEntity", columnName = "notifyPeople")
@DeleteColumn(tableName = "SettingsEntity", columnName = "notifyVehicles")
@DeleteColumn(tableName = "SettingsEntity", columnName = "notifyAnimals")
class CategorySwitchesMovedToZones : AutoMigrationSpec

/**
 * 10 -> 11: the property plan (a bird's-eye Home layout with cameras placed on it) was removed,
 * and its two tables go with it. Nothing else referenced them, so the drop is the whole change;
 * an install that had switched to the map lands back on the list.
 */
@DeleteTable(tableName = "CameraPlacementEntity")
@DeleteTable(tableName = "HomeLayoutEntity")
class PropertyPlanDropped : AutoMigrationSpec

/**
 * 28 -> 29: automatic presence stopped being a switch. A tracked phone (a release build on a real
 * phone) always follows the geofence and the LAN, so the "Automatic" choice has nothing to keep.
 */
@DeleteColumn(tableName = "SettingsEntity", columnName = "automaticPresence")
class AutomaticPresenceSwitchDropped : AutoMigrationSpec

@Database(
    entities = [
        ConnectionHistoryEntity::class,
        CameraEntity::class,
        NestCameraEntity::class,
        CameraLayoutEntity::class,
        SettingsEntity::class,
        AlertZoneRuleEntity::class,
        PlaybackPreferencesEntity::class,
        DeviceIdentityEntity::class,
        MomentEventEntity::class,
        ChartPreferencesEntity::class,
        WatchedSymbolEntity::class,
        FinancePreferencesEntity::class,
        WeatherPlaceEntity::class,
        WeatherPreferencesEntity::class,
        WeatherReportEntity::class,
        WeatherNoticeEntity::class,
        MapTileEntity::class,
        FitnessExerciseEntity::class,
        FitnessSetEntity::class,
        FitnessWorkoutEntity::class,
        FitnessPhaseEntity::class,
        FitnessBodyweightEntity::class,
        FitnessHeartSettingsEntity::class,
        FitnessHeartSummaryEntity::class,
        FinanceSavedEntity::class,
        FitnessPreferencesEntity::class,
        AtlasVisitEntity::class,
        AtlasMoveEntity::class,
        AtlasTrackEntity::class,
        AtlasPlaceEntity::class,
        AtlasYearEntity::class,
        AtlasStateEntity::class,
    ],
    version = 31,
    autoMigrations = [
        AutoMigration(from = 3, to = 4),
        AutoMigration(from = 4, to = 5, spec = SettingsPlaceholdersDropped::class),
        AutoMigration(from = 5, to = 6, spec = CategorySwitchesMovedToZones::class),
        // 6 -> 7: the "only strangers" switch (SettingsEntity.quietFamiliarPeople, default off).
        AutoMigration(from = 6, to = 7),
        // 7 -> 8: the detail player's quality and sound choices ([PlaybackPreferencesEntity], a new table).
        AutoMigration(from = 7, to = 8),
        // 8 -> 9: automatic presence — SettingsEntity.automaticPresence (default off) and this
        // install's relay identity ([DeviceIdentityEntity], a new table).
        AutoMigration(from = 8, to = 9),
        // 9 -> 10: the property plan — where each camera sat and which layout the Home tab was
        // showing, both new tables. Kept so an install still on 9 can step through 10 to 11.
        AutoMigration(from = 9, to = 10),
        // 10 -> 11: the property plan is gone; both of its tables are dropped.
        AutoMigration(from = 10, to = 11, spec = PropertyPlanDropped::class),
        // 11 -> 12: the Moments feed's on-device copy of the detections it has been shown
        // ([MomentEventEntity], a new table), so the feed opens on what it had rather than empty.
        AutoMigration(from = 11, to = 12),
        // 12 -> 13: quiet hours and "only when everyone's away" — four SettingsEntity columns,
        // all defaulting to off (the window defaults to 10 PM to 7 AM, unused until switched on).
        AutoMigration(from = 12, to = 13),
        // 13 -> 14: the finance charts' look and feel ([ChartPreferencesEntity], a new table).
        AutoMigration(from = 13, to = 14),
        // 14 -> 15: the finance watchlist's own symbols and positions ([WatchedSymbolEntity], a new table).
        AutoMigration(from = 14, to = 15),
        // 15 -> 16: the finance app's preferences — the Economy tab's tone
        // ([FinancePreferencesEntity], a new table).
        AutoMigration(from = 15, to = 16),
        // 16 -> 17: when each point of a cached detection's path was recorded
        // (MomentEventEntity.pathEpochSeconds, default empty), so a car that drove in and has sat
        // there since can be told from one still driving.
        AutoMigration(from = 16, to = 17),
        // 17 -> 18: the weather app — its saved places, preferences, each place's last forecast,
        // the notifications it has sent and the radar map's tiles, all new tables (WeatherEntities.kt).
        AutoMigration(from = 17, to = 18),
        // 18 -> 19: the fitness app — its exercises, every set, the workouts, the phases and the
        // weigh-ins, all new tables (FitnessEntities.kt).
        AutoMigration(from = 18, to = 19),
        // 19 -> 20: the fitness app's heart rate — the zones' settings and the chosen sensor
        // ([FitnessHeartSettingsEntity]) and each workout's time in zone ([FitnessHeartSummaryEntity]),
        // both new tables. Nothing already there is touched.
        AutoMigration(from = 19, to = 20),
        // 20 -> 21: what the finance app last fetched, kept to open on without a connection
        // ([FinanceSavedEntity], a new table). Nothing already there is touched.
        AutoMigration(from = 20, to = 21),
        // 21 -> 22: the fitness app's preferences — which figure performs each exercise
        // ([FitnessPreferencesEntity], a new table). Nothing already there is touched.
        AutoMigration(from = 21, to = 22),
        // 22 -> 23: the atlas app's copy of the location history the relay keeps — its visits,
        // moves, paths, places, and which years of it this device holds, all new tables
        // (AtlasEntities.kt). Nothing already there is touched.
        AutoMigration(from = 22, to = 23),
        // 23 -> 24: what the drawer's Finance card shows (FinancePreferencesEntity.drawerItems),
        // defaulting to the S&P 500 and net worth it always showed.
        AutoMigration(from = 23, to = 24),
        // 24 -> 25: how the Nest cameras' pictures sit in their boxes
        // (PlaybackPreferencesEntity.nestFit, default "Fit").
        AutoMigration(from = 24, to = 25),
        // 25 -> 26: the Home page's own camera records — the Nest cameras the server last listed
        // ([NestCameraEntity]) and each camera's place and orientation ([CameraLayoutEntity]),
        // both new tables. Nothing already there is touched.
        AutoMigration(from = 25, to = 26),
        // 26 -> 27: each camera's crop (CameraLayoutEntity.cropZoom / cropCenterX / cropCenterY,
        // default the whole picture) and a Nest camera's smaller stream for the cards
        // (NestCameraEntity.gridStreamName, default none).
        AutoMigration(from = 26, to = 27),
        // 27 -> 28: whether a camera is left off the Home page (CameraLayoutEntity.hidden, default
        // shown).
        AutoMigration(from = 27, to = 28),
        AutoMigration(from = 28, to = 29, spec = AutomaticPresenceSwitchDropped::class),
        AutoMigration(from = 29, to = 30),
        AutoMigration(from = 30, to = 31),
    ],
)
@ConstructedBy(AppDatabaseConstructor::class)
abstract class AppDatabase : RoomDatabase() {
    abstract fun connectionHistoryDao(): ConnectionHistoryDao
    abstract fun cameraDao(): CameraDao
    abstract fun cameraListDao(): CameraListDao
    abstract fun settingsDao(): SettingsDao
    abstract fun momentsDao(): MomentsDao
    abstract fun weatherDao(): WeatherDao
    abstract fun fitnessDao(): FitnessDao
    abstract fun financeSavedDao(): FinanceSavedDao
    abstract fun atlasDao(): AtlasDao
}

// The Room compiler generates the `actual` implementations for each target.
@Suppress("KotlinNoActualForExpect")
expect object AppDatabaseConstructor : RoomDatabaseConstructor<AppDatabase> {
    override fun initialize(): AppDatabase
}

/**
 * Builds the platform's DAOs. On Android, JVM (desktop), and iOS these are backed by a single
 * shared real Room/SQLite database instance (via [androidx.sqlite:sqlite-bundled]) — each
 * `createXDao` call returns a DAO from that same instance, never opening a second connection.
 * That artifact doesn't yet publish a JS/Wasm driver, so the web target falls back to
 * non-persistent in-memory DAOs ([InMemoryConnectionHistoryDao], [InMemoryCameraDao],
 * [InMemoryCameraListDao], [InMemorySettingsDao], [InMemoryMomentsDao], [InMemoryWeatherDao], [InMemoryFitnessDao],
 * [InMemoryFinanceSavedDao], [InMemoryAtlasDao]).
 */
expect fun createConnectionHistoryDao(context: PlatformContext): ConnectionHistoryDao
expect fun createCameraDao(context: PlatformContext): CameraDao
expect fun createCameraListDao(context: PlatformContext): CameraListDao
expect fun createSettingsDao(context: PlatformContext): SettingsDao
expect fun createMomentsDao(context: PlatformContext): MomentsDao
expect fun createWeatherDao(context: PlatformContext): WeatherDao
expect fun createFitnessDao(context: PlatformContext): FitnessDao
expect fun createFinanceSavedDao(context: PlatformContext): FinanceSavedDao
expect fun createAtlasDao(context: PlatformContext): AtlasDao
