package com.meticulouscreations.homesafe.di

import com.meticulouscreations.homesafe.Platform
import com.meticulouscreations.homesafe.PlatformContext
import com.meticulouscreations.homesafe.appicon.AppIconSwitcher
import com.meticulouscreations.homesafe.appicon.AppShortcutPinner
import com.meticulouscreations.homesafe.appicon.createAppIconSwitcher
import com.meticulouscreations.homesafe.appicon.createAppShortcutPinner
import com.meticulouscreations.homesafe.data.ASSISTANT_KEYS
import com.meticulouscreations.homesafe.data.ApiKeyStore
import com.meticulouscreations.homesafe.data.ApiKeyStoreName
import com.meticulouscreations.homesafe.data.AtlasDao
import com.meticulouscreations.homesafe.data.BackgroundDoors
import com.meticulouscreations.homesafe.data.BiometricCredentialStore
import com.meticulouscreations.homesafe.data.CAMERA_LINKS_STORE
import com.meticulouscreations.homesafe.data.CameraDao
import com.meticulouscreations.homesafe.data.CameraListDao
import com.meticulouscreations.homesafe.data.ConnectionHistoryDao
import com.meticulouscreations.homesafe.data.DetectionAlertService
import com.meticulouscreations.homesafe.data.DeviceRegistrar
import com.meticulouscreations.homesafe.data.FinanceSavedDao
import com.meticulouscreations.homesafe.data.FitnessDao
import com.meticulouscreations.homesafe.data.FitnessRunDao
import com.meticulouscreations.homesafe.data.FitnessSyncDao
import com.meticulouscreations.homesafe.data.GoogleHomeApp
import com.meticulouscreations.homesafe.data.LiveStreamPrefetcher
import com.meticulouscreations.homesafe.data.MAPS_KEYS
import com.meticulouscreations.homesafe.data.MomentsDao
import com.meticulouscreations.homesafe.data.PushedAlertActions
import com.meticulouscreations.homesafe.data.PushedAlertMedia
import com.meticulouscreations.homesafe.data.SettingsDao
import com.meticulouscreations.homesafe.data.SkiDao
import com.meticulouscreations.homesafe.data.WeatherDao
import com.meticulouscreations.homesafe.data.createAlertNotifier
import com.meticulouscreations.homesafe.data.createApiKeyStore
import com.meticulouscreations.homesafe.data.createAtlasDao
import com.meticulouscreations.homesafe.data.createBiometricCredentialStore
import com.meticulouscreations.homesafe.data.createCameraDao
import com.meticulouscreations.homesafe.data.createCameraListDao
import com.meticulouscreations.homesafe.data.createClipDownloader
import com.meticulouscreations.homesafe.data.createConnectionHistoryDao
import com.meticulouscreations.homesafe.data.createDeviceInfo
import com.meticulouscreations.homesafe.data.createFinanceSavedDao
import com.meticulouscreations.homesafe.data.createFitnessDao
import com.meticulouscreations.homesafe.data.createFitnessRunDao
import com.meticulouscreations.homesafe.data.createFitnessSyncDao
import com.meticulouscreations.homesafe.data.createGeofenceMonitor
import com.meticulouscreations.homesafe.data.createGoogleHomeApp
import com.meticulouscreations.homesafe.data.createIdentityCheck
import com.meticulouscreations.homesafe.data.createMomentsDao
import com.meticulouscreations.homesafe.data.createNotificationMute
import com.meticulouscreations.homesafe.data.createPushTokenProvider
import com.meticulouscreations.homesafe.data.createSettingsDao
import com.meticulouscreations.homesafe.data.createSkiDao
import com.meticulouscreations.homesafe.data.createWeatherDao
import com.meticulouscreations.homesafe.domain.platform.AlertNotifier
import com.meticulouscreations.homesafe.domain.platform.ClipDownloader
import com.meticulouscreations.homesafe.domain.platform.DeviceInfo
import com.meticulouscreations.homesafe.domain.platform.GeofenceMonitor
import com.meticulouscreations.homesafe.domain.platform.IdentityCheck
import com.meticulouscreations.homesafe.domain.platform.NotificationMute
import com.meticulouscreations.homesafe.domain.platform.PushTokenProvider
import com.meticulouscreations.homesafe.domain.repository.ConnectionRepository
import com.meticulouscreations.homesafe.domain.repository.PresenceAutomation
import com.meticulouscreations.homesafe.domain.repository.PresenceRepository
import com.meticulouscreations.homesafe.domain.repository.SettingsRepository
import com.meticulouscreations.homesafe.finance.data.FinanceTipLedger
import com.meticulouscreations.homesafe.finance.data.createFinanceTipLedger
import com.meticulouscreations.homesafe.fitness.data.RelayHealthSource
import com.meticulouscreations.homesafe.fitness.data.createHealthSource
import com.meticulouscreations.homesafe.fitness.data.createHeartRateLink
import com.meticulouscreations.homesafe.fitness.data.createRunLocation
import com.meticulouscreations.homesafe.fitness.domain.HealthAvailability
import com.meticulouscreations.homesafe.fitness.domain.HealthSource
import com.meticulouscreations.homesafe.fitness.domain.HeartRateLink
import com.meticulouscreations.homesafe.fitness.domain.RunLocation
import com.meticulouscreations.homesafe.getPlatform
import com.meticulouscreations.homesafe.network.FrigateApiClient
import com.meticulouscreations.homesafe.network.LocalNetworkAccess
import com.meticulouscreations.homesafe.network.NetworkMonitor
import com.meticulouscreations.homesafe.network.PushRelayApi
import com.meticulouscreations.homesafe.network.TailnetProbe
import com.meticulouscreations.homesafe.network.TailscaleApp
import com.meticulouscreations.homesafe.network.createLocalNetworkAccess
import com.meticulouscreations.homesafe.network.createNetworkMonitor
import com.meticulouscreations.homesafe.network.createTailnetProbe
import com.meticulouscreations.homesafe.network.createTailscaleApp
import com.meticulouscreations.homesafe.network.jsonOffMain
import com.meticulouscreations.homesafe.text.TextLoader
import com.meticulouscreations.homesafe.ui.components.LivePlayerPrefetch
import com.meticulouscreations.homesafe.ui.components.createLivePlayerPrefetch
import com.meticulouscreations.homesafe.weather.data.WeatherAlertCheck
import com.meticulouscreations.homesafe.weather.data.WeatherBackgroundServices
import com.meticulouscreations.homesafe.weather.data.createWeatherCheckScheduler
import com.meticulouscreations.homesafe.weather.data.createWeatherNotifier
import com.meticulouscreations.homesafe.weather.domain.WeatherCheckScheduler
import com.meticulouscreations.homesafe.weather.domain.WeatherNotifier
import com.meticulouscreations.homesafe.weather.ski.data.SkiBrowser
import com.meticulouscreations.homesafe.weather.ski.data.SkiNoticeCheck
import com.meticulouscreations.homesafe.weather.ski.data.createSkiBrowser
import dev.zacsweers.metro.AppScope
import dev.zacsweers.metro.Named
import dev.zacsweers.metro.Provider
import dev.zacsweers.metro.Provides
import dev.zacsweers.metro.SingleIn
import dev.zacsweers.metrox.viewmodel.ViewModelGraph
import io.ktor.client.HttpClient
import io.ktor.client.plugins.HttpTimeout
import io.ktor.client.plugins.contentnegotiation.ContentNegotiation
import io.ktor.client.plugins.cookies.AcceptAllCookiesStorage
import io.ktor.client.plugins.cookies.CookiesStorage
import io.ktor.client.plugins.cookies.HttpCookies
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.serialization.json.Json
import kotlin.time.Clock
import kotlin.time.ExperimentalTime

/**
 * The app's single Metro graph. Layered as the Android architecture guide describes:
 *
 * - **UI** (`ui/`, `viewmodel/`): composables obtain view models through Metro's
 *   `metroViewModel()` / `assistedMetroViewModel()`, backed by [HomeSafeViewModelFactory];
 *   view models depend only on `domain` use cases.
 * - **Domain** (`domain/`): use cases, models, and the interfaces the domain needs satisfied —
 *   repositories and platform ports. No knowledge of Room, Ktor, or Frigate's URL layout.
 * - **Data** (`data/`, `network/`): repository implementations that choose between the local
 *   data sources (Room DAOs, the biometric store) and the remote ones (the Frigate API client),
 *   plus the per-platform ports (notifications, downloads).
 *
 * Use cases self-register via `@Inject`, repository implementations via `@ContributesBinding`,
 * and view models via `@ContributesIntoMap`, so this file only lists what needs a hand-written
 * provider (platform factories, the HTTP client) and the few things platform entry points read.
 *
 * The graph itself is declared per platform ([AndroidAppGraph], [IosAppGraph]), each extending
 * this: Metro's runtime tracing wants the root graph's factory to take `androidx.tracing.Tracer`,
 * which only Android has. Everything else, bindings and accessors alike, lives here.
 */
interface AppGraph :
    ViewModelGraph,
    BackgroundServices,
    WeatherBackgroundServices {

    /**
     * The one shared Ktor client. Login stores Frigate's session cookie on it, so anything else
     * that must hit the authenticated API — including Coil loading camera snapshots — has to
     * go through this same instance rather than its own cookie-less client.
     */
    val httpClient: HttpClient

    /** What the platform handed the graph at creation; the live-player warm-up needs it at start. */
    val platformContext: PlatformContext

    val connectionRepository: ConnectionRepository
    val settingsRepository: SettingsRepository
    val pushRelayApi: PushRelayApi

    /** Started once by [com.meticulouscreations.homesafe.App]; posts notifications for new detections while the app runs. */
    val detectionAlertService: DetectionAlertService

    /** Started once by [com.meticulouscreations.homesafe.App]; Android's messaging service also reaches it on token rotation. */
    override val deviceRegistrar: DeviceRegistrar

    /** A pushed notification's picture and clip, for Android's messaging service (which may have woken with no session). */
    override val pushedAlertMedia: PushedAlertMedia

    /** A pushed notification's buttons ("Not a person", Undo), for Android's notification receiver (no session either). */
    override val pushedAlertActions: PushedAlertActions

    /** The doors as they stand, for Android's Quick Settings tile (which asks with no Activity, and maybe no session). */
    override val backgroundDoors: BackgroundDoors

    /**
     * Started once by [com.meticulouscreations.homesafe.App]. Also the entry point for what the OS
     * wakes on a geofence crossing or a reboot (Android receivers, iOS's launch), which builds a
     * graph of its own to reach it.
     */
    override val presenceAutomation: PresenceAutomation

    /** Started once by [com.meticulouscreations.homesafe.App]; starts the Home grid's players while a sign-in is in flight. */
    val liveStreamPrefetcher: LiveStreamPrefetcher

    /**
     * The weather app's look at the forecast for notifications. Started by
     * [com.meticulouscreations.homesafe.App]; also what the platform's background job runs
     * (Android's worker, iOS's background refresh), from a graph with no UI.
     */
    override val weatherAlertCheck: WeatherAlertCheck
    override val skiNoticeCheck: SkiNoticeCheck

    @Provides
    fun providePlatform(): Platform = getPlatform()

    /** Wall-clock time for view models, so tests can substitute a fixed one. */
    @OptIn(ExperimentalTime::class)
    @Provides
    fun provideClock(): Clock = Clock.System

    /** Reads string resources for text the platform shows outside the UI, so tests can substitute it. */
    @Provides
    fun provideTextLoader(): TextLoader = TextLoader.Resources

    @SingleIn(AppScope::class)
    @Provides
    fun provideConnectionHistoryDao(platformContext: PlatformContext): ConnectionHistoryDao =
        createConnectionHistoryDao(platformContext)

    @SingleIn(AppScope::class)
    @Provides
    fun provideCameraDao(platformContext: PlatformContext): CameraDao =
        createCameraDao(platformContext)

    @SingleIn(AppScope::class)
    @Provides
    fun provideCameraListDao(platformContext: PlatformContext): CameraListDao =
        createCameraListDao(platformContext)

    @SingleIn(AppScope::class)
    @Provides
    fun provideSettingsDao(platformContext: PlatformContext): SettingsDao =
        createSettingsDao(platformContext)

    @SingleIn(AppScope::class)
    @Provides
    fun provideMomentsDao(platformContext: PlatformContext): MomentsDao =
        createMomentsDao(platformContext)

    @SingleIn(AppScope::class)
    @Provides
    fun provideWeatherDao(platformContext: PlatformContext): WeatherDao =
        createWeatherDao(platformContext)

    @SingleIn(AppScope::class)
    @Provides
    fun provideFitnessDao(platformContext: PlatformContext): FitnessDao =
        createFitnessDao(platformContext)

    /** The runs recorded in the fitness app with the phone's GPS. */
    @SingleIn(AppScope::class)
    @Provides
    fun provideFitnessRunDao(platformContext: PlatformContext): FitnessRunDao =
        createFitnessRunDao(platformContext)

    /** A real browser for what resorts' ticket shops only give one. */
    @SingleIn(AppScope::class)
    @Provides
    fun provideSkiBrowser(platformContext: PlatformContext): SkiBrowser = createSkiBrowser(platformContext)

    /** What the Weather app's Ski tab plans and last fetched. */
    @SingleIn(AppScope::class)
    @Provides
    fun provideSkiDao(platformContext: PlatformContext): SkiDao =
        createSkiDao(platformContext)

    /** What the fitness app last agreed with the server about the log and the runs. */
    @SingleIn(AppScope::class)
    @Provides
    fun provideFitnessSyncDao(platformContext: PlatformContext): FitnessSyncDao =
        createFitnessSyncDao(platformContext)

    /** What the finance app last fetched, for opening on without a connection. */
    @SingleIn(AppScope::class)
    @Provides
    fun provideFinanceSavedDao(platformContext: PlatformContext): FinanceSavedDao =
        createFinanceSavedDao(platformContext)

    /** The atlas app's copy of the location history, for opening on without a connection. */
    @SingleIn(AppScope::class)
    @Provides
    fun provideAtlasDao(platformContext: PlatformContext): AtlasDao =
        createAtlasDao(platformContext)

    @SingleIn(AppScope::class)
    @Provides
    fun provideBiometricCredentialStore(platformContext: PlatformContext): BiometricCredentialStore =
        createBiometricCredentialStore(platformContext)

    /** The fingerprint or face check the finance app asks for while there is no server to vouch for whoever is holding the phone. */
    @SingleIn(AppScope::class)
    @Provides
    fun provideIdentityCheck(platformContext: PlatformContext): IdentityCheck = createIdentityCheck(platformContext)

    @SingleIn(AppScope::class)
    @Provides
    fun provideNetworkMonitor(platformContext: PlatformContext): NetworkMonitor =
        createNetworkMonitor(platformContext)

    @SingleIn(AppScope::class)
    @Provides
    fun provideLocalNetworkAccess(platformContext: PlatformContext): LocalNetworkAccess =
        createLocalNetworkAccess(platformContext)

    @SingleIn(AppScope::class)
    @Provides
    fun provideTailnetProbe(): TailnetProbe = createTailnetProbe()

    @SingleIn(AppScope::class)
    @Provides
    fun provideTailscaleApp(platformContext: PlatformContext): TailscaleApp = createTailscaleApp(platformContext)

    @SingleIn(AppScope::class)
    @Provides
    fun provideGoogleHomeApp(platformContext: PlatformContext): GoogleHomeApp = createGoogleHomeApp(platformContext)

    @SingleIn(AppScope::class)
    @Provides
    fun provideAppIconSwitcher(platformContext: PlatformContext): AppIconSwitcher = createAppIconSwitcher(platformContext)

    @SingleIn(AppScope::class)
    @Provides
    fun provideAppShortcutPinner(platformContext: PlatformContext): AppShortcutPinner = createAppShortcutPinner(platformContext)

    /** The assistant's Anthropic key, sealed by the platform. */
    @Named(ASSISTANT_KEYS)
    @SingleIn(AppScope::class)
    @Provides
    fun provideAssistantKeys(platformContext: PlatformContext): ApiKeyStore = createApiKeyStore(platformContext, ApiKeyStoreName.ASSISTANT)

    /** The maps' Google key and provider choice, sealed by the platform (see `BaseMaps`). */
    @Named(MAPS_KEYS)
    @SingleIn(AppScope::class)
    @Provides
    fun provideMapsKeys(platformContext: PlatformContext): ApiKeyStore = createApiKeyStore(platformContext, ApiKeyStoreName.MAPS)

    /** The relay's linked cameras, kept on the device for a cold start (see `CameraLinksRepositoryImpl`). */
    @Named(CAMERA_LINKS_STORE)
    @SingleIn(AppScope::class)
    @Provides
    fun provideCameraLinksStore(platformContext: PlatformContext): ApiKeyStore = createApiKeyStore(platformContext, ApiKeyStoreName.CAMERAS)

    @SingleIn(AppScope::class)
    @Provides
    fun provideClipDownloader(platformContext: PlatformContext, httpClient: HttpClient): ClipDownloader =
        createClipDownloader(platformContext, httpClient)

    @SingleIn(AppScope::class)
    @Provides
    fun provideAlertNotifier(platformContext: PlatformContext): AlertNotifier =
        createAlertNotifier(platformContext)

    @SingleIn(AppScope::class)
    @Provides
    fun providePushTokenProvider(platformContext: PlatformContext): PushTokenProvider =
        createPushTokenProvider(platformContext)

    /** Settings → Notifications' "Mute all notifications", kept on the device. */
    @SingleIn(AppScope::class)
    @Provides
    fun provideNotificationMute(platformContext: PlatformContext): NotificationMute = createNotificationMute(platformContext)

    @SingleIn(AppScope::class)
    @Provides
    fun provideLivePlayerPrefetch(platformContext: PlatformContext): LivePlayerPrefetch = createLivePlayerPrefetch(platformContext)

    @SingleIn(AppScope::class)
    @Provides
    fun provideDeviceInfo(platformContext: PlatformContext): DeviceInfo = createDeviceInfo(platformContext)

    @SingleIn(AppScope::class)
    @Provides
    fun provideWeatherNotifier(platformContext: PlatformContext): WeatherNotifier = createWeatherNotifier(platformContext)

    @SingleIn(AppScope::class)
    @Provides
    fun provideWeatherCheckScheduler(platformContext: PlatformContext): WeatherCheckScheduler = createWeatherCheckScheduler(platformContext)

    /** The radio under the fitness app's heart rate; `HeartRateMonitorImpl` is what uses it. */
    @SingleIn(AppScope::class)
    @Provides
    fun provideHeartRateLink(platformContext: PlatformContext): HeartRateLink = createHeartRateLink(platformContext)

    /** The phone's GPS, which the fitness app records runs with (`RunRecorderImpl`). */
    @SingleIn(AppScope::class)
    @Provides
    fun provideRunLocation(platformContext: PlatformContext): RunLocation = createRunLocation(platformContext)

    /** The device's health store, which the fitness app reads steps, sleep and runs from (`HealthViewModel`); with none here, what this login's phone last read from its own. */
    @SingleIn(AppScope::class)
    @Provides
    fun provideHealthSource(platformContext: PlatformContext, fromThePhone: RelayHealthSource): HealthSource =
        createHealthSource(platformContext).takeIf { it.availability() != HealthAvailability.UNSUPPORTED } ?: fromThePhone

    /** How often the finance app's nudges have been shown on this install. */
    @SingleIn(AppScope::class)
    @Provides
    fun provideFinanceTipLedger(platformContext: PlatformContext): FinanceTipLedger = createFinanceTipLedger(platformContext)

    /**
     * The monitor reports crossings to the automation and the automation drives the monitor, so
     * the automation side is a [Provider]: resolved on the first crossing, not at construction.
     */
    @SingleIn(AppScope::class)
    @Provides
    fun provideGeofenceMonitor(platformContext: PlatformContext, automation: Provider<PresenceAutomation>): GeofenceMonitor =
        createGeofenceMonitor(platformContext) { exited -> automation().onGeofenceTransition(exited) }

    @OptIn(ExperimentalTime::class)
    @SingleIn(AppScope::class)
    @Provides
    fun provideDetectionAlertService(
        apiClient: FrigateApiClient,
        connectionRepository: ConnectionRepository,
        settingsRepository: SettingsRepository,
        presenceRepository: PresenceRepository,
        alertNotifier: AlertNotifier,
        deviceRegistrar: DeviceRegistrar,
        notificationMute: NotificationMute,
        appScope: CoroutineScope,
        clock: Clock,
        textLoader: TextLoader,
    ): DetectionAlertService = DetectionAlertService(
        apiClient = apiClient,
        connectionRepository = connectionRepository,
        settingsRepository = settingsRepository,
        presenceRepository = presenceRepository,
        notifier = alertNotifier,
        pushRegistered = deviceRegistrar.pushRegistered,
        muted = notificationMute.muted,
        scope = appScope,
        clock = { clock.now().toEpochMilliseconds() / 1000.0 },
        pollIntervalMs = DETECTION_POLL_INTERVAL_MS,
        textLoader = textLoader,
    )

    /** An app-lifetime scope for background work that outlives any one screen, e.g. following network changes. */
    @SingleIn(AppScope::class)
    @Provides
    fun provideAppCoroutineScope(): CoroutineScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    /**
     * The jar behind [provideHttpClient]'s cookie plugin, shared with [FrigateApiClient] so a
     * session issued at one of the server's addresses can be filed under the other — the plugin
     * only reads from it.
     */
    @SingleIn(AppScope::class)
    @Provides
    fun provideCookieStorage(): CookiesStorage = AcceptAllCookiesStorage()

    @SingleIn(AppScope::class)
    @Provides
    fun provideHttpClient(cookieStorage: CookiesStorage): HttpClient = HttpClient {
        // Decoded off the main thread: most callers are view models (see jsonOffMain).
        install(ContentNegotiation) {
            jsonOffMain(Json { ignoreUnknownKeys = true })
        }
        install(HttpCookies) { storage = cookieStorage }
        install(HttpTimeout) {
            requestTimeoutMillis = 10_000
        }
    }
}

/** How often the alert poller asks Frigate for new detections; one small request per tick. */
private const val DETECTION_POLL_INTERVAL_MS = 15_000L

/**
 * The app graph for this platform: [AndroidAppGraph] or [IosAppGraph], the `@DependencyGraph`s that
 * extend [AppGraph]. Each platform declares its own because Android's takes the Tracing 2.0
 * `Tracer` that Metro's runtime tracing needs, a type iOS doesn't have.
 */
expect fun createAppGraph(platformContext: PlatformContext): AppGraph
