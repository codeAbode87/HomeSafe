package com.meticulouscreations.homesafe.viewmodel

import com.meticulouscreations.homesafe.domain.model.ActiveConnection
import com.meticulouscreations.homesafe.domain.model.Camera
import com.meticulouscreations.homesafe.domain.model.CameraLinks
import com.meticulouscreations.homesafe.domain.model.ConnectionRecord
import com.meticulouscreations.homesafe.domain.model.DetectionBox
import com.meticulouscreations.homesafe.domain.model.MomentCategory
import com.meticulouscreations.homesafe.domain.model.MomentEvent
import com.meticulouscreations.homesafe.domain.model.MomentsPaging
import com.meticulouscreations.homesafe.domain.model.PhantomSpot
import com.meticulouscreations.homesafe.domain.model.RecordingStream
import com.meticulouscreations.homesafe.domain.model.SavedCredentials
import com.meticulouscreations.homesafe.domain.model.VisitKind
import com.meticulouscreations.homesafe.domain.platform.ClipDownloadProgress
import com.meticulouscreations.homesafe.domain.platform.ClipDownloader
import com.meticulouscreations.homesafe.domain.repository.CameraLinksRepository
import com.meticulouscreations.homesafe.domain.repository.CameraRepository
import com.meticulouscreations.homesafe.domain.repository.ConnectionRepository
import com.meticulouscreations.homesafe.domain.repository.MediaUrlRepository
import com.meticulouscreations.homesafe.domain.repository.MomentsRepository
import com.meticulouscreations.homesafe.domain.repository.PhantomRepository
import com.meticulouscreations.homesafe.domain.usecase.DownloadMomentClipUseCase
import com.meticulouscreations.homesafe.domain.usecase.GetEventThumbnailUrlUseCase
import com.meticulouscreations.homesafe.domain.usecase.GetMomentClipStreamUseCase
import com.meticulouscreations.homesafe.domain.usecase.GetRecordingSnapshotUrlUseCase
import com.meticulouscreations.homesafe.domain.usecase.LoadOlderMomentsUseCase
import com.meticulouscreations.homesafe.domain.usecase.MarkNotAPersonUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObserveCameraLinksUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObserveCamerasUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObserveCurrentServerUrlUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObserveMomentsErrorUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObserveMomentsPagingUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObserveMomentsUseCase
import com.meticulouscreations.homesafe.domain.usecase.ObservePhantomSpotsUseCase
import com.meticulouscreations.homesafe.domain.usecase.RefreshCameraLinksUseCase
import com.meticulouscreations.homesafe.domain.usecase.RefreshMomentsUseCase
import com.meticulouscreations.homesafe.domain.usecase.RefreshPhantomSpotsUseCase
import com.meticulouscreations.homesafe.domain.usecase.ShowMomentsBeforeUseCase
import com.meticulouscreations.homesafe.domain.usecase.ShowMomentsFromCameraUseCase
import com.meticulouscreations.homesafe.domain.usecase.UndoNotAPersonUseCase
import com.meticulouscreations.homesafe.text.UiText
import com.meticulouscreations.homesafe.text.asUiText
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.biometric_name_generic
import homesafe.shared.generated.resources.moments_clip_count
import homesafe.shared.generated.resources.moments_not_a_person_mark_failed
import homesafe.shared.generated.resources.moments_title_came_and_went
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import kotlin.test.AfterTest
import kotlin.test.BeforeTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlin.test.fail
import kotlin.time.Clock
import kotlin.time.Duration.Companion.days
import kotlin.time.ExperimentalTime
import kotlin.time.Instant

/**
 * The feed's filters: which cards survive a camera and a type picked together, that the camera
 * is asked of the server, and what the camera filter makes of a camera the server stops listing.
 */
@OptIn(ExperimentalCoroutinesApi::class, ExperimentalTime::class)
class MomentsViewModelTest {

    // viewModelScope dispatches on Dispatchers.Main, which the JVM test target has no implementation of.
    private val dispatcher = StandardTestDispatcher()

    @BeforeTest fun setUp() = Dispatchers.setMain(dispatcher)

    @AfterTest fun tearDown() = Dispatchers.resetMain()

    /** Narrows on [showCamera] the way the server does, and remembers every camera it was told. */
    private class FakeMoments(private val events: List<MomentEvent>) : MomentsRepository {
        val camera = MutableStateFlow<String?>("left over from an earlier feed")
        val cameraCalls = mutableListOf<String?>()
        val beforeCalls = mutableListOf<Double?>()
        var refreshCalls = 0

        /** While set, a refresh waits on it: the server still thinking. */
        var refreshAnswer: CompletableDeferred<Unit>? = null
        override fun observeMoments(): Flow<List<MomentEvent>> = camera.map { c -> events.filter { c == null || it.cameraName == c } }
        override fun observeError(): Flow<UiText?> = flowOf(null)
        override fun observePaging(): Flow<MomentsPaging> = flowOf(MomentsPaging())
        override suspend fun loadOlder() = Unit
        override fun showBefore(epochSeconds: Double?) {
            beforeCalls += epochSeconds
        }
        override fun showCamera(cameraName: String?) {
            cameraCalls += cameraName
            camera.value = cameraName
        }
        override fun observeRecentMoments(cameraName: String, limit: Int, lookbackSeconds: Double): Flow<List<MomentEvent>> = fail("unused")
        override suspend fun readRecentMoments(cameraName: String, limit: Int, lookbackSeconds: Double) = fail("unused")
        override fun observeMomentsBetween(cameraName: String, afterEpochSeconds: Double, beforeEpochSeconds: Double): Flow<List<MomentEvent>> = fail("unused")
        override fun nameCar(eventId: String, subLabel: String) = Unit
        override suspend fun refresh() {
            refreshCalls++
            refreshAnswer?.await()
        }
        override suspend fun getClipStream(eventId: String): RecordingStream = RecordingStream("http://frigate.test:8971/clip/$eventId", emptyMap())
        override suspend fun getClipDownloadUrl(eventId: String): RecordingStream = fail("unused")
    }

    private class FakeCameras(cameras: List<Camera>) : CameraRepository {
        val flow = MutableStateFlow(cameras)
        override fun observeCameras(): Flow<List<Camera>> = flow
    }

    private object FakeMediaUrls : MediaUrlRepository {
        override fun liveStreamUrl(serverUrl: String, streamName: String, audioCodecs: List<String>) = fail("unused")
        override fun liveWebRtcSignalingUrl(serverUrl: String, streamName: String) = fail("unused")
        override fun liveStillUrl(serverUrl: String, streamName: String) = "$serverUrl/still/$streamName"
        override fun cameraSnapshotUrl(serverUrl: String, cameraName: String, height: Int?, cacheBuster: Long?) = fail("unused")
        override fun eventThumbnailUrl(serverUrl: String, eventId: String) = "$serverUrl/thumb/$eventId"
        override fun recordingSnapshotUrl(serverUrl: String, cameraName: String, epochSeconds: Double, height: Int?) = "$serverUrl/snapshot/$cameraName/$epochSeconds"
    }

    private object FakeConnection : ConnectionRepository {
        override val currentServerUrl = MutableStateFlow<String?>("http://frigate.test:8971")
        override val activeConnection: StateFlow<ActiveConnection?> = MutableStateFlow(null)
        override val mostRecentConnection: Flow<ConnectionRecord?> = flowOf(null)
        override val biometricLoginAvailable = false
        override val biometricDisplayName = Res.string.biometric_name_generic
        override fun hasSavedBiometricCredentials() = false
        override suspend fun connect(serverUrl: String, localUrl: String?, username: String, password: String) = fail("unused")
        override suspend fun signInWithBiometrics(onCredentialsUnlocked: () -> Unit) = fail("unused")
        override suspend fun saveBiometricCredentials(credentials: SavedCredentials) = fail("unused")
        override fun forgetBiometricCredentials() = Unit
        override fun onAppVisibilityChanged(visible: Boolean) = Unit
    }

    /** The relay's phantom spots: whatever [spots] holds, and a mark that fails while [refuse] is set. */
    private class FakePhantoms : PhantomRepository {
        override val spots = MutableStateFlow<List<PhantomSpot>>(emptyList())
        var refreshCalls = 0
        var refuse = false
        override suspend fun refresh(): Result<Unit> {
            refreshCalls++
            return Result.success(Unit)
        }
        override suspend fun markNotAPerson(eventId: String): Result<PhantomSpot> {
            if (refuse) return Result.failure(IllegalStateException("Relay answered 502"))
            val spot = PhantomSpot(eventId, "front_door", DetectionBox(0.1, 0.3, 0.2, 0.4))
            spots.value += spot
            return Result.success(spot)
        }
        override suspend fun undoNotAPerson(eventId: String): Result<Unit> {
            spots.value = spots.value.filterNot { it.eventId == eventId }
            return Result.success(Unit)
        }
    }

    /** The relay's linked cameras: whatever [links] holds. */
    private class FakeLinks : CameraLinksRepository {
        override val links = MutableStateFlow(CameraLinks.NONE)
        var refreshCalls = 0
        override suspend fun refresh(): Result<Unit> {
            refreshCalls++
            return Result.success(Unit)
        }
    }

    private object NoDownloads : ClipDownloader {
        override suspend fun download(url: String, headers: Map<String, String>, fileName: String, onProgress: (ClipDownloadProgress) -> Unit): Result<Unit> = fail("unused")
    }

    private fun event(id: String, camera: String, label: String) = MomentEvent(
        id = id,
        cameraName = camera,
        label = label,
        subLabel = null,
        startEpochSeconds = 1_789_400_000.0 - id.hashCode().mod(1000),
        endEpochSeconds = 1_789_400_010.0,
        topScore = 0.9,
        hasClip = true,
        hasSnapshot = false,
    )

    private val feed = listOf(
        event("a", "front_door", "person"),
        event("b", "front_door", "car"),
        event("c", "backyard", "person"),
        event("d", "backyard", "dog"),
    )

    private inner class Harness(cameras: List<Camera> = listOf(Camera("front_door", true), Camera("backyard", true)), events: List<MomentEvent> = feed) {
        val moments = FakeMoments(events)
        val cameraRepo = FakeCameras(cameras)
        val phantoms = FakePhantoms()
        val links = FakeLinks()

        /** What the phone's clock says. */
        var now: Instant = Instant.fromEpochSeconds(1_789_400_000)
        val viewModel = MomentsViewModel(
            observeMomentsUseCase = ObserveMomentsUseCase(moments),
            observeMomentsErrorUseCase = ObserveMomentsErrorUseCase(moments),
            observeMomentsPagingUseCase = ObserveMomentsPagingUseCase(moments),
            observeCurrentServerUrlUseCase = ObserveCurrentServerUrlUseCase(FakeConnection),
            observeCamerasUseCase = ObserveCamerasUseCase(cameraRepo),
            loadOlderMomentsUseCase = LoadOlderMomentsUseCase(moments),
            showMomentsBeforeUseCase = ShowMomentsBeforeUseCase(moments),
            showMomentsFromCameraUseCase = ShowMomentsFromCameraUseCase(moments),
            refreshMomentsUseCase = RefreshMomentsUseCase(moments),
            getMomentClipStreamUseCase = GetMomentClipStreamUseCase(moments),
            downloadMomentClipUseCase = DownloadMomentClipUseCase(moments, NoDownloads),
            getEventThumbnailUrlUseCase = GetEventThumbnailUrlUseCase(FakeMediaUrls),
            getRecordingSnapshotUrlUseCase = GetRecordingSnapshotUrlUseCase(FakeMediaUrls),
            observePhantomSpotsUseCase = ObservePhantomSpotsUseCase(phantoms),
            refreshPhantomSpotsUseCase = RefreshPhantomSpotsUseCase(phantoms),
            markNotAPersonUseCase = MarkNotAPersonUseCase(phantoms),
            undoNotAPersonUseCase = UndoNotAPersonUseCase(phantoms),
            observeCameraLinksUseCase = ObserveCameraLinksUseCase(links),
            refreshCameraLinksUseCase = RefreshCameraLinksUseCase(links),
            feedDispatcher = dispatcher,
            clock = object : Clock {
                override fun now(): Instant = this@Harness.now
            },
        )
    }

    /** uiState is `WhileSubscribed`: with nothing collecting it would sit at its initial value. */
    private fun TestScope.state(viewModel: MomentsViewModel): MomentsUiState {
        backgroundScope.launch { viewModel.uiState.collect {} }
        advanceUntilIdle()
        return viewModel.uiState.value
    }

    private val MomentsUiState.ids get() = groups.flatMap { g -> g.items.map { it.event.id } }.sorted()

    @Test
    fun theCameraListIsTheServersInItsOrderAndNothingIsNarrowedAtFirst() = runTest(dispatcher) {
        val state = state(Harness().viewModel)
        assertEquals(listOf(MomentCameraOption("front_door", "Front Door"), MomentCameraOption("backyard", "Backyard")), state.cameras)
        assertNull(state.selectedCamera)
        assertEquals(listOf("a", "b", "c", "d"), state.ids)
    }

    @Test
    fun aFilterChangedAfterMidnightGroupsByTheNewDay() = runTest(dispatcher) {
        // Nothing polls to say the day has changed (a past day's feed stops once it is fetched),
        // but the filter is a rebuild, and that reads the day afresh.
        val harness = Harness()
        val before = state(harness.viewModel).groups.map { it.dateGroup }
        harness.now += 1.days

        harness.viewModel.selectCategory(MomentCategory.PEOPLE)
        advanceUntilIdle()
        harness.viewModel.selectCategory(MomentCategory.ALL)
        advanceUntilIdle()

        val after = harness.viewModel.uiState.value
        assertEquals(listOf("a", "b", "c", "d"), after.ids)
        assertNotEquals(before, after.groups.map { it.dateGroup })
    }

    @Test
    fun aNewFeedUndoesANarrowingAnEarlierOneLeftOnTheRepository() = runTest(dispatcher) {
        val harness = Harness()
        state(harness.viewModel)
        assertEquals(listOf<String?>(null), harness.moments.cameraCalls)
        assertEquals(listOf("a", "b", "c", "d"), harness.viewModel.uiState.value.ids)
    }

    @Test
    fun aNewFeedOpensLiveWhateverDayAnEarlierOneLeftOnTheRepository() = runTest(dispatcher) {
        val harness = Harness()
        val state = state(harness.viewModel)
        assertNull(state.historyDay)
        assertEquals(listOf<Double?>(null), harness.moments.beforeCalls, "the repository is told the feed is live, as the chip says")
    }

    @Test
    fun aPullToRefreshAsksTheServerAndShowsUntilItAnswers() = runTest(dispatcher) {
        val harness = Harness()
        val answer = CompletableDeferred<Unit>()
        harness.moments.refreshAnswer = answer
        state(harness.viewModel)

        harness.viewModel.refresh()
        advanceUntilIdle()
        assertEquals(true, harness.viewModel.uiState.value.refreshing)
        harness.viewModel.refresh()
        advanceUntilIdle()
        assertEquals(1, harness.moments.refreshCalls, "a second pull while one is running is the same refresh")

        answer.complete(Unit)
        advanceUntilIdle()
        assertEquals(false, harness.viewModel.uiState.value.refreshing)
    }

    @Test
    fun aFastAnswerStillShowsTheRefreshForAMoment() = runTest(dispatcher) {
        val harness = Harness()
        state(harness.viewModel)
        harness.viewModel.refresh()
        testScheduler.advanceTimeBy(100)
        testScheduler.runCurrent()
        assertEquals(1, harness.moments.refreshCalls)
        assertEquals(true, harness.viewModel.uiState.value.refreshing, "the server answered at once, but the scan runs its sweep")
        advanceUntilIdle()
        assertEquals(false, harness.viewModel.uiState.value.refreshing)
    }

    @Test
    fun onlyAnUnnamedPersonCanBeMarkedNotAPerson() = runTest(dispatcher) {
        val items = state(Harness().viewModel).groups.flatMap { it.items }.associateBy { it.event.id }
        assertEquals(mapOf("a" to true, "b" to false, "c" to true, "d" to false), items.mapValues { it.value.canMarkNotPerson })
    }

    @Test
    fun theFeedAsksTheRelayForItsPhantomsAndHidesThem() = runTest(dispatcher) {
        val harness = Harness()
        harness.phantoms.spots.value = listOf(PhantomSpot("c", "backyard", DetectionBox(0.1, 0.3, 0.2, 0.4)))
        assertEquals(listOf("a", "b", "d"), state(harness.viewModel).ids)
        assertEquals(1, harness.phantoms.refreshCalls)
    }

    @Test
    fun markingNotAPersonHidesTheCardAndOffersUndo() = runTest(dispatcher) {
        val harness = Harness()
        val person = state(harness.viewModel).groups.flatMap { it.items }.first { it.event.id == "a" }.event
        harness.viewModel.markNotAPerson(person)
        testScheduler.runCurrent()
        assertEquals(listOf("b", "c", "d"), harness.viewModel.uiState.value.ids)
        assertEquals(person, harness.viewModel.notAPersonState.value.marked)

        harness.viewModel.undoNotAPerson()
        testScheduler.runCurrent()
        assertEquals(listOf("a", "b", "c", "d"), harness.viewModel.uiState.value.ids)
        assertEquals(NotAPersonUiState(), harness.viewModel.notAPersonState.value)
    }

    @Test
    fun aMarkTheRelayRefusesSaysSoAndHidesNothing() = runTest(dispatcher) {
        val harness = Harness()
        harness.phantoms.refuse = true
        val person = state(harness.viewModel).groups.flatMap { it.items }.first { it.event.id == "a" }.event
        harness.viewModel.markNotAPerson(person)
        testScheduler.runCurrent()
        assertEquals(listOf("a", "b", "c", "d"), harness.viewModel.uiState.value.ids)
        assertEquals(UiText.of(Res.string.moments_not_a_person_mark_failed, "Relay answered 502"), harness.viewModel.notAPersonState.value.error)
        harness.viewModel.dismissNotAPerson()
        assertEquals(NotAPersonUiState(), harness.viewModel.notAPersonState.value)
    }

    @Test
    fun theUndoOfferLetsItselfGo() = runTest(dispatcher) {
        val harness = Harness()
        val person = state(harness.viewModel).groups.flatMap { it.items }.first { it.event.id == "a" }.event
        harness.viewModel.markNotAPerson(person)
        testScheduler.runCurrent()
        assertEquals(person, harness.viewModel.notAPersonState.value.marked)
        advanceUntilIdle()
        assertEquals(NotAPersonUiState(), harness.viewModel.notAPersonState.value, "the offer went, the card stays hidden")
        assertEquals(listOf("b", "c", "d"), harness.viewModel.uiState.value.ids)
    }

    @Test
    fun aCarCannotBeMarkedNotAPerson() = runTest(dispatcher) {
        val harness = Harness()
        val car = state(harness.viewModel).groups.flatMap { it.items }.first { it.event.id == "b" }.event
        harness.viewModel.markNotAPerson(car)
        advanceUntilIdle()
        assertEquals(NotAPersonUiState(), harness.viewModel.notAPersonState.value)
        assertEquals(0, harness.phantoms.spots.value.size)
    }

    @Test
    fun pickingACameraAsksTheServerForOnlyItsMoments() = runTest(dispatcher) {
        val harness = Harness()
        state(harness.viewModel)
        harness.viewModel.selectCamera("backyard")
        advanceUntilIdle()
        val state = harness.viewModel.uiState.value
        assertEquals(MomentCameraOption("backyard", "Backyard"), state.selectedCamera)
        assertEquals(listOf("c", "d"), state.ids)
        assertEquals(listOf(null, "backyard"), harness.moments.cameraCalls)
    }

    @Test
    fun aCameraAndATypeNarrowTogether() = runTest(dispatcher) {
        val harness = Harness()
        harness.viewModel.selectCamera("front_door")
        harness.viewModel.selectCategory(MomentCategory.PEOPLE)
        assertEquals(listOf("a"), state(harness.viewModel).ids)
    }

    @Test
    fun clearingTheCameraShowsEveryCameraAgain() = runTest(dispatcher) {
        val harness = Harness()
        harness.viewModel.selectCamera("front_door")
        state(harness.viewModel)
        harness.viewModel.selectCamera(null)
        advanceUntilIdle()
        assertEquals(listOf("a", "b", "c", "d"), harness.viewModel.uiState.value.ids)
    }

    @Test
    fun aCameraTheServerStopsListingFallsBackToEveryCamera() = runTest(dispatcher) {
        val harness = Harness()
        harness.viewModel.selectCamera("backyard")
        state(harness.viewModel)
        harness.cameraRepo.flow.value = listOf(Camera("front_door", true))
        advanceUntilIdle()
        val state = harness.viewModel.uiState.value
        assertNull(state.selectedCamera)
        assertEquals(listOf("a", "b", "c", "d"), state.ids)
        assertNull(harness.moments.cameraCalls.last(), "the server is asked for every camera again, too")
    }

    @Test
    fun aPickedCameraHoldsWhileTheCameraListIsStillEmpty() = runTest(dispatcher) {
        val harness = Harness(cameras = emptyList())
        harness.viewModel.selectCamera("backyard")
        val state = state(harness.viewModel)
        assertEquals(MomentCameraOption("backyard", "Backyard"), state.selectedCamera)
        assertEquals(listOf("c", "d"), state.ids)
    }

    /** One person's visit in five clips, the household's car coming and going, and a stranger's car. */
    private val evening: List<MomentEvent> = run {
        val t0 = 1_789_390_000.0
        fun at(id: String, offset: Double, label: String = "person", camera: String = "backyard", sub: String? = null) =
            MomentEvent(id, camera, label, sub, t0 + offset, t0 + offset + 10, 0.9, hasClip = true, hasSnapshot = false)
        List(5) { at("p$it", it * 20.0) } +
            List(3) { at("t$it", 600.0 + it * 400, label = "car", camera = "front_door", sub = "andrews_tesla") } +
            at("stranger", 3_000.0, label = "car", camera = "front_door")
    }

    @Test
    fun aVisitIsOneCardThatListsItsClips() = runTest(dispatcher) {
        val items = state(Harness(events = evening).viewModel).groups.flatMap { it.items }
        assertEquals(listOf(VisitKind.SINGLE, VisitKind.ROUTINE, VisitKind.VISIT), items.map { it.kind }, "newest first")
        val visit = items.last()
        assertEquals("p0", visit.key)
        assertEquals("p0", visit.event.id, "the card plays the visit's first clip")
        assertEquals(listOf("p0", "p1", "p2", "p3", "p4"), visit.clips.map { it.event.id })
        assertEquals(UiText.plural(Res.plurals.moments_clip_count, 5), visit.presentation.clipCountLabel)
        assertEquals("http://frigate.test:8971/thumb/p0", visit.thumbnailUrl)
        assertEquals(UiText.plural(Res.plurals.moments_title_came_and_went, 3, "Andrew's Tesla".asUiText(), 3), items[1].presentation.title)
    }

    @Test
    fun overlappingDetectionsAreOneCardAndAVisitListsOneRowPerTake() = runTest(dispatcher) {
        val t0 = 1_789_480_000.0
        fun person(id: String, start: Double, end: Double) =
            MomentEvent(id, "front_yard", "person", null, t0 + start, t0 + end, 0.9, hasClip = true, hasSnapshot = false)
        // Two people crossing together, one of them re-found: the same 22 seconds of footage three times.
        val together = listOf(person("a", 0.0, 22.0), person("b", 4.0, 17.0), person("c", 10.0, 17.0))
        val alone = state(Harness(events = together).viewModel).groups.flatMap { it.items }.single()
        assertEquals(VisitKind.SINGLE, alone.kind)
        assertEquals("a", alone.event.id)
        assertEquals(emptyList(), alone.clips)
        assertNull(alone.presentation.clipCountLabel)

        val withLater = together + person("d", 60.0, 65.0) + person("e", 62.0, 90.0)
        val visit = state(Harness(events = withLater).viewModel).groups.flatMap { it.items }.single()
        assertEquals(VisitKind.VISIT, visit.kind)
        assertEquals(listOf("a", "e"), visit.clips.map { it.event.id }, "one row per stretch of footage, playing the clip that covers it")
        assertEquals(UiText.plural(Res.plurals.moments_clip_count, 2), visit.presentation.clipCountLabel)
    }

    @Test
    fun onlyAnUnnamedCarCanBeTaggedAsAKnownCar() = runTest(dispatcher) {
        val items = state(Harness(events = evening).viewModel).groups.flatMap { it.items }.associateBy { it.key }
        assertEquals(true, items.getValue("stranger").canTagCar)
        assertEquals(false, items.getValue("t0").canTagCar, "Andrew's Tesla is already named")
        assertEquals(listOf(false, false, false), items.getValue("t0").clips.map { it.canTagCar })
        assertEquals(false, items.getValue("p0").canTagCar, "a person")
    }

    @Test
    fun unfamiliarOnlyHidesTheHouseholdsCarsAndRecognisedPeople() = runTest(dispatcher) {
        val named = MomentEvent("andrew", "front_door", "person", "andrew", 1_789_395_000.0, 1_789_395_010.0, 0.9, hasClip = true, hasSnapshot = false)
        val harness = Harness(events = evening + named)
        state(harness.viewModel)
        harness.viewModel.setUnfamiliarOnly(true)
        advanceUntilIdle()
        val state = harness.viewModel.uiState.value
        assertEquals(true, state.unfamiliarOnly)
        assertEquals(listOf("p0", "stranger"), state.ids)
        harness.viewModel.selectCategory(MomentCategory.VEHICLES)
        advanceUntilIdle()
        assertEquals(listOf("stranger"), harness.viewModel.uiState.value.ids, "and combines with the type")
    }

    @Test
    fun aVisitPlaysStraightThroughItsClipsAndStopsAtTheEnd() = runTest(dispatcher) {
        val harness = Harness(events = evening)
        val visit = state(harness.viewModel).groups.flatMap { it.items }.single { it.kind == VisitKind.VISIT }
        harness.viewModel.toggleExpanded(visit.clips[3].event)
        advanceUntilIdle()

        harness.viewModel.onClipEnded()
        advanceUntilIdle()
        assertEquals("p4", harness.viewModel.uiState.value.expandedEventId, "the next clip plays on its own")
        assertEquals(true, harness.viewModel.uiState.value.clipRequest?.playWhenReady)

        harness.viewModel.onClipEnded()
        advanceUntilIdle()
        val ended = harness.viewModel.uiState.value
        assertEquals("p4", ended.expandedEventId, "the last clip stays open")
        assertEquals(false, ended.clipRequest?.playWhenReady, "and rests on its last frame")

        harness.viewModel.toggleClipPaused()
        advanceUntilIdle()
        val again = harness.viewModel.uiState.value.clipRequest
        assertEquals(true, again?.playWhenReady)
        assertEquals(0L, again?.seek?.positionMs, "a tap plays it again from the start")
    }

    /** Someone crossing the Front Yard to the Front Door, the two cameras linked. */
    private val walkUp: List<MomentEvent> = run {
        val t0 = 1_789_399_000.0
        listOf(
            MomentEvent("yard", "hikvision_1", "person", null, t0, t0 + 20, 0.9, hasClip = true, hasSnapshot = false, zones = listOf("front_lawn")),
            MomentEvent("door", "amcrest_1", "person", null, t0 + 50, t0 + 80, 0.9, hasClip = true, hasSnapshot = false, zones = listOf("porch")),
        )
    }

    private fun linkedHarness() = Harness(cameras = listOf(Camera("hikvision_1", true), Camera("amcrest_1", true)), events = walkUp).apply {
        links.links.value = CameraLinks(listOf(listOf("hikvision_1", "amcrest_1")))
    }

    @Test
    fun aPersonWalkingBetweenLinkedCamerasIsOneCardThatNamesEachClipsCamera() = runTest(dispatcher) {
        val harness = linkedHarness()
        val visit = state(harness.viewModel).groups.flatMap { it.items }.single()
        assertEquals(1, harness.links.refreshCalls, "asked for once the server is known")
        assertEquals(VisitKind.VISIT, visit.kind)
        assertEquals(listOf("yard", "door"), visit.clips.map { it.event.id }, "the yard, then the door")
        assertEquals(listOf("Front Yard", "Front Door"), visit.clips.map { it.cameraLabel })
        assertEquals(listOf("hikvision_1", "amcrest_1"), visit.cameras)
        assertEquals(listOf("hikvision_1", "amcrest_1"), state(harness.viewModel).visitCameras("door"), "what full screen hands on")
    }

    @Test
    fun withoutLinksOrNarrowedToOneCameraItIsThatCamerasPart() = runTest(dispatcher) {
        val unlinked = Harness(cameras = listOf(Camera("hikvision_1", true), Camera("amcrest_1", true)), events = walkUp)
        val items = state(unlinked.viewModel).groups.flatMap { it.items }
        assertEquals(listOf("door", "yard"), items.map { it.key }, "two cards, as before")
        assertTrue(items.all { it.cameras.isEmpty() && it.clips.isEmpty() })

        val harness = linkedHarness()
        state(harness.viewModel)
        harness.viewModel.selectCamera("amcrest_1")
        advanceUntilIdle()
        val door = harness.viewModel.uiState.value.groups.flatMap { it.items }.single()
        assertEquals("door", door.key)
        assertEquals(VisitKind.SINGLE, door.kind)
        assertEquals(emptyList(), door.cameras)
    }

    @Test
    fun aVisitAcrossCamerasPlaysOnFromTheYardToTheDoor() = runTest(dispatcher) {
        val harness = linkedHarness()
        val visit = state(harness.viewModel).groups.flatMap { it.items }.single()
        harness.viewModel.toggleExpanded(visit.clips[0].event)
        advanceUntilIdle()
        harness.viewModel.onClipEnded()
        advanceUntilIdle()
        val state = harness.viewModel.uiState.value
        assertEquals("door", state.expandedEventId)
        assertEquals("http://frigate.test:8971/snapshot/amcrest_1/${walkUp[1].startEpochSeconds}", state.clipPosterUrl, "the door's own picture")
    }

    @Test
    fun aRoutineDoesNotPlayOnIntoItsNextSighting() = runTest(dispatcher) {
        val harness = Harness(events = evening)
        val routine = state(harness.viewModel).groups.flatMap { it.items }.single { it.kind == VisitKind.ROUTINE }
        harness.viewModel.toggleExpanded(routine.clips[0].event)
        advanceUntilIdle()

        harness.viewModel.onClipEnded()
        advanceUntilIdle()
        assertEquals(routine.clips[0].event.id, harness.viewModel.uiState.value.expandedEventId)
    }

    @Test
    fun aTapPausesTheOpenClipAndAnotherPlaysItOn() = runTest(dispatcher) {
        val harness = Harness()
        state(harness.viewModel)
        harness.viewModel.toggleExpanded(feed[0])
        advanceUntilIdle()

        harness.viewModel.toggleClipPaused()
        advanceUntilIdle()
        assertEquals(false, harness.viewModel.uiState.value.clipRequest?.playWhenReady)
        harness.viewModel.toggleClipPaused()
        advanceUntilIdle()
        val playing = harness.viewModel.uiState.value.clipRequest
        assertEquals(true, playing?.playWhenReady)
        assertNull(playing?.seek, "playing on is not a seek")
    }
}
