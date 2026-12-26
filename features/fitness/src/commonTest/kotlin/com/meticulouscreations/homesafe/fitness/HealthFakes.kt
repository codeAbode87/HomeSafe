package com.meticulouscreations.homesafe.fitness

import com.meticulouscreations.homesafe.fitness.data.HealthRelayApi
import com.meticulouscreations.homesafe.fitness.data.HealthSendAnswer
import com.meticulouscreations.homesafe.fitness.data.HealthSendRequest
import com.meticulouscreations.homesafe.fitness.data.HealthSnapshot
import com.meticulouscreations.homesafe.fitness.data.HealthTrackRequest
import com.meticulouscreations.homesafe.fitness.data.HealthTrackRows
import com.meticulouscreations.homesafe.fitness.domain.FitnessLogSync
import com.meticulouscreations.homesafe.fitness.domain.FitnessSyncStatus
import com.meticulouscreations.homesafe.fitness.domain.HealthAvailability
import com.meticulouscreations.homesafe.fitness.domain.HealthKind
import com.meticulouscreations.homesafe.fitness.domain.HealthReadings
import com.meticulouscreations.homesafe.fitness.domain.HealthSample
import com.meticulouscreations.homesafe.fitness.domain.HealthSource
import com.meticulouscreations.homesafe.fitness.domain.HealthUpload
import com.meticulouscreations.homesafe.fitness.domain.RecorderProblem
import com.meticulouscreations.homesafe.fitness.domain.Recording
import com.meticulouscreations.homesafe.fitness.domain.RoutePoint
import com.meticulouscreations.homesafe.fitness.domain.Run
import com.meticulouscreations.homesafe.fitness.domain.RunGoal
import com.meticulouscreations.homesafe.fitness.domain.RunRecord
import com.meticulouscreations.homesafe.fitness.domain.RunRecorder
import com.meticulouscreations.homesafe.fitness.domain.RunTrack
import com.meticulouscreations.homesafe.fitness.domain.SleepSession
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.flow.MutableStateFlow

/**
 * A health store for tests: the test says what it holds and what the user has allowed, and
 * reads back what was asked of it.
 */
internal class FakeHealthSource(var available: HealthAvailability = HealthAvailability.AVAILABLE) : HealthSource {
    var allowed: Set<HealthKind> = emptySet()

    /** What the user allows when asked; null when the sheet doesn't come up, as after two refusals. */
    var grantsWhenAsked: Set<HealthKind>? = null
    var asked = 0
    var managed = 0

    var steps: Map<Long, Long> = emptyMap()
    var sleeps: List<SleepSession> = emptyList()
    var resting: List<HealthSample> = emptyList()
    var variability: List<HealthSample> = emptyList()
    var runRecords: List<RunRecord> = emptyList()
    var tracks: Map<String, RunTrack> = emptyMap()
    var heart: List<HealthSample> = emptyList()

    /** The routes the user hands over when asked, by run. */
    var routes: Map<String, List<RoutePoint>> = emptyMap()

    /** Kinds the store can't be read for just now. */
    var failing: Set<HealthKind> = emptySet()

    /** The store can't say what is allowed just now. */
    var grantsFailing = false

    /** When set, reading runs waits on it: a store slow to add up a run's totals. */
    var runsHeld: CompletableDeferred<Unit>? = null

    /** Every read asked for, in order, by what it was of. */
    val reads = mutableListOf<String>()

    private fun <T> read(name: String, kind: HealthKind, value: T): T {
        reads += name
        check(kind in allowed) { "$name read without being allowed" }
        check(kind !in failing) { "the store is away" }
        return value
    }

    override fun availability() = available

    override suspend fun granted(): Set<HealthKind> {
        check(!grantsFailing) { "the store is away" }
        return allowed
    }

    override suspend fun request(): Set<HealthKind> {
        asked++
        grantsWhenAsked?.let { allowed = allowed + it }
        return allowed
    }

    override fun manage(): Boolean {
        managed++
        return true
    }

    override suspend fun stepsByDay(fromEpochDay: Long, toEpochDay: Long) = read("steps", HealthKind.STEPS, steps.filterKeys { it in fromEpochDay..toEpochDay })

    override suspend fun sleep(fromEpochSeconds: Long, toEpochSeconds: Long) = read("sleep", HealthKind.SLEEP, sleeps)

    override suspend fun restingHeartRates(fromEpochSeconds: Long, toEpochSeconds: Long) = read("resting", HealthKind.RESTING_HEART_RATE, resting)

    override suspend fun heartRateVariability(fromEpochSeconds: Long, toEpochSeconds: Long) = read("variability", HealthKind.HEART_RATE_VARIABILITY, variability)

    override suspend fun runs(fromEpochSeconds: Long, toEpochSeconds: Long): List<RunRecord> {
        runsHeld?.await()
        return read("runs", HealthKind.EXERCISE, runRecords.filter { it.startEpochSeconds in fromEpochSeconds..toEpochSeconds })
    }

    /** As the real store does: the heart rate and the distance of a track only where each is allowed. */
    override suspend fun track(run: RunRecord): RunTrack = read("track ${run.id}", HealthKind.EXERCISE, tracks[run.id] ?: RunTrack()).let {
        it.copy(heart = if (HealthKind.HEART_RATE in allowed) it.heart else emptyList(), distance = if (HealthKind.DISTANCE in allowed) it.distance else emptyList())
    }

    override suspend fun heartRate(fromEpochSeconds: Long, toEpochSeconds: Long) =
        read("heart", HealthKind.HEART_RATE, heart.filter { it.epochSeconds in fromEpochSeconds..toEpochSeconds })

    override suspend fun requestRoute(runId: String): List<RoutePoint> {
        reads += "route $runId"
        return routes[runId].orEmpty()
    }
}

/** A [HealthUpload] for tests: it keeps what it was given, and fails when told to. */
internal class FakeHealthUpload : HealthUpload {
    val sent = mutableListOf<Pair<HealthReadings, List<Run>>>()
    val routes = mutableListOf<Pair<String, List<RoutePoint>>>()
    var clears = 0
    var failing = false

    override suspend fun send(readings: HealthReadings, recorded: List<Run>) {
        check(!failing) { "the server is away" }
        sent += readings to recorded
    }

    override suspend fun sendRoute(run: RunRecord, route: List<RoutePoint>) {
        check(!failing) { "the server is away" }
        routes += run.id to route
    }

    override suspend fun clear() {
        check(!failing) { "the server is away" }
        clears++
    }
}

/** The relay's side of a health copy, as `fitness_health_save` and the rest in `relay/relay.py` do it (`FitnessHealthTest` holds them to that). */
internal class FakeHealthRelay : HealthRelayApi {
    var snapshot: HealthSnapshot? = null
    var device: String? = null
    var listed: Map<String, String> = emptyMap()
    val tracks = mutableMapOf<String, Pair<String, HealthTrackRows>>()
    val sentTracks = mutableListOf<String>()
    var sends = 0
    var failing = false

    private fun answer() = check(!failing) { "the relay is away" }

    override suspend fun send(url: String, request: HealthSendRequest): HealthSendAnswer {
        answer()
        sends++
        snapshot = request.snapshot
        device = request.device
        listed = request.tracks
        tracks.entries.removeAll { (id, held) -> request.tracks[id] != held.first }
        return HealthSendAnswer(tracks.mapValues { it.value.first })
    }

    override suspend fun sendTrack(url: String, request: HealthTrackRequest): Boolean {
        answer()
        sentTracks += request.id
        if (listed[request.id] != request.fingerprint) return false
        tracks[request.id] = request.fingerprint to request.track
        return true
    }

    override suspend fun clear(url: String, device: String) {
        answer()
        if (device != this.device) return
        snapshot = null
        tracks.clear()
    }

    override suspend fun read(url: String): HealthSnapshot? {
        answer()
        return snapshot
    }

    override suspend fun readTrack(url: String, id: String): HealthTrackRows? {
        answer()
        return tracks[id]?.second
    }
}

/** A run recorder for tests: it records nothing, and keeps count of what it was asked. */
internal class FakeRunRecorder(override val isSupported: Boolean = true) : RunRecorder {
    override val recording = MutableStateFlow<Recording?>(null)
    override val problem = MutableStateFlow<RecorderProblem?>(null)
    val asked = mutableListOf<String>()

    override fun start(goal: RunGoal?) {
        asked += "start"
    }

    override fun pause() {
        asked += "pause"
    }

    override fun resume() {
        asked += "resume"
    }

    override fun finish() {
        asked += "finish"
    }

    override fun discard() {
        asked += "discard"
    }
}

/** A [FitnessLogSync] that says what it is told to, and counts who is following it. */
class FakeFitnessLogSync : FitnessLogSync {
    override val status = MutableStateFlow(FitnessSyncStatus.SIGNED_OUT)
    var following = 0

    /** What the followers asked for, newest last: whether each wanted to hear often. */
    val asked = mutableListOf<Boolean>()

    override suspend fun follow(often: Boolean) {
        asked += often
        following++
        try {
            awaitCancellation()
        } finally {
            following--
        }
    }
}
