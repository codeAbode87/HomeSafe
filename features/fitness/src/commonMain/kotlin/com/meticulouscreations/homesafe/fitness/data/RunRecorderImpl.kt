package com.meticulouscreations.homesafe.fitness.data

import com.meticulouscreations.homesafe.fitness.data.LiveRun.Session
import com.meticulouscreations.homesafe.fitness.domain.RecordedRun
import com.meticulouscreations.homesafe.fitness.domain.RecordedRuns
import com.meticulouscreations.homesafe.fitness.domain.RecorderProblem
import com.meticulouscreations.homesafe.fitness.domain.Recording
import com.meticulouscreations.homesafe.fitness.domain.RunEnds
import com.meticulouscreations.homesafe.fitness.domain.RunEvent
import com.meticulouscreations.homesafe.fitness.domain.RunEventKind
import com.meticulouscreations.homesafe.fitness.domain.RunGoal
import com.meticulouscreations.homesafe.fitness.domain.RunLocation
import com.meticulouscreations.homesafe.fitness.domain.RunRecorder
import com.meticulouscreations.homesafe.fitness.domain.RunTracker
import com.meticulouscreations.homesafe.ui.localUtcOffsetSeconds
import dev.zacsweers.metro.AppScope
import dev.zacsweers.metro.ContributesBinding
import dev.zacsweers.metro.Inject
import dev.zacsweers.metro.SingleIn
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlin.time.Clock

/**
 * [RunRecorder] over the phone's GPS ([RunLocation]), keeping each run in [RecordedRuns] as it
 * goes: what happened is written every [FLUSH_MILLIS] or so, so a run the app was stopped in the
 * middle of loses a few seconds at most. Such a run is finished, where its positions stopped,
 * when the app next starts; one that never got anywhere is thrown away.
 *
 * A run nobody ended ends itself: once the phone has gone nowhere for [IDLE_END_MILLIS] (or the
 * run has stood paused that long) it is finished, so the GPS isn't kept on all night. And however
 * a run is finished, it is kept as ending where the running did ([RunEnds]), by the phone's
 * positions alone here; the heart and a band's session are held against it once they have been
 * read (`HealthViewModel`).
 *
 * The run itself is the process's ([LiveRun.process]), not the app graph's: Android builds the
 * graph again with the Activity (left with Back and opened again mid-run, say) without stopping
 * the old one, and the recorder on the new graph must take up the run the old one is still
 * recording rather than finish it as cut short.
 *
 * Everything that changes the run happens under one lock, in the order it was asked for.
 */
@SingleIn(AppScope::class)
@ContributesBinding(AppScope::class)
class RunRecorderImpl internal constructor(
    private val location: RunLocation,
    private val runs: RecordedRuns,
    private val appScope: CoroutineScope,
    private val clock: Clock,
    private val live: LiveRun,
) : RunRecorder {
    @Inject
    constructor(location: RunLocation, runs: RecordedRuns, appScope: CoroutineScope, clock: Clock) : this(location, runs, appScope, clock, LiveRun.process)

    override val isSupported: Boolean = location.isSupported

    override val recording: StateFlow<Recording?> = live.recording.asStateFlow()

    override val problem: StateFlow<RecorderProblem?> = live.problem.asStateFlow()

    private val lock get() = live.lock
    private var session: Session?
        get() = live.session
        set(value) {
            live.session = value
        }
    private var starting: Job? = null

    init {
        if (isSupported) {
            appScope.launch {
                lock.withLock {
                    // Once a process: by the time a later graph's recorder comes, the run in hand is a live one.
                    if (!live.salvaged) {
                        live.salvaged = true
                        salvage()
                    }
                }
            }
        }
    }

    private fun now(): Long = clock.now().toEpochMilliseconds()

    override fun start(goal: RunGoal?) {
        if (!isSupported || session != null || starting?.isActive == true) return
        starting = appScope.launch {
            if (!location.hasPermission() && !location.requestPermission()) {
                live.problem.value = RecorderProblem.LOCATION_REFUSED
                return@launch
            }
            live.problem.value = null
            lock.withLock {
                if (session != null) return@withLock
                val at = now()
                val id = "app-$at"
                val offset = localUtcOffsetSeconds(at / 1_000.0)
                runs.begin(id, at, offset)
                val started = Session(id, RunTracker(at), goal, offset, lastFlushAt = at, lastTravelAt = at)
                session = started
                publish(started, at)
                started.job = appScope.launch { follow(started) }
            }
        }
    }

    override fun pause() = mark(RunEventKind.PAUSE)

    override fun resume() = mark(RunEventKind.RESUME)

    private fun mark(kind: RunEventKind) {
        appScope.launch {
            lock.withLock {
                val current = session ?: return@withLock
                val at = now()
                record(current, RunEvent(kind, at), at)
                flush(current, at)
                current.paused.value = current.tracker.paused
                publish(current, at)
            }
        }
    }

    override fun finish() = end(keep = true)

    override fun discard() = end(keep = false)

    private fun end(keep: Boolean) {
        appScope.launch {
            lock.withLock {
                val current = session ?: return@withLock
                close(current, keep, now())
            }
        }
    }

    /** Ends [current] at [at]. Under the lock, and never from the run's own job, which this stops. */
    private suspend fun close(current: Session, keep: Boolean, at: Long) {
        session = null
        current.job?.cancel()
        if (keep) {
            // When the recording stopped, which the last position doesn't say if the GPS had gone by then.
            record(current, RunEvent(RunEventKind.FINISH, at), at)
            flush(current, at)
            runs.finish(settled(current.tracker.finished(current.id, at, current.utcOffsetSeconds)))
        } else {
            runs.delete(current.id)
        }
        live.recording.value = null
    }

    /** [run] as it is kept: ended where the running did, when it was left recording long after. */
    private suspend fun settled(run: RecordedRun): RecordedRun = RunEnds.settled(run, runs.events(run.id)) ?: run

    /** Takes the GPS's positions into [current] for as long as it is the run, and keeps its time and signal fresh on screen. */
    private suspend fun follow(current: Session) = coroutineScope {
        launch {
            while (true) {
                delay(TICK_MILLIS)
                lock.withLock {
                    if (session !== current) return@withLock
                    val at = now()
                    if (at - current.lastFlushAt >= FLUSH_MILLIS) flush(current, at)
                    publish(current, at)
                    if (!current.tracker.paused && current.tracker.metersSince(at - TRAVEL_WINDOW_MILLIS) >= LEAST_TRAVEL_METERS) current.lastTravelAt = at
                    if (at - current.lastTravelAt >= IDLE_END_MILLIS && !current.ending) {
                        // Nobody is running this any more. Ended from outside this job, which ending it stops.
                        current.ending = true
                        appScope.launch { lock.withLock { if (session === current) close(current, keep = true, now()) } }
                    }
                }
            }
        }
        location.fixes(current.paused).collect { fix ->
            lock.withLock {
                if (session !== current) return@withLock
                val at = now()
                record(current, RunEvent.of(fix), at)
                publish(current, at)
            }
        }
    }

    private suspend fun record(current: Session, event: RunEvent, at: Long) {
        current.tracker.apply(event)
        current.pending += event
        if (current.pending.size >= FLUSH_EVENTS || at - current.lastFlushAt >= FLUSH_MILLIS) flush(current, at)
    }

    private suspend fun flush(current: Session, at: Long) {
        current.lastFlushAt = at
        if (current.pending.isEmpty()) return
        val events = current.pending.toList()
        current.pending.clear()
        runs.append(current.id, events)
    }

    private fun publish(current: Session, at: Long) {
        val shown = current.tracker.recording(current.id, at).copy(goal = current.goal)
        live.recording.value = shown
        location.notify(shown)
    }

    /** Finishes the runs the app was stopped in the middle of, where their positions stopped, or throws away those that never got anywhere. */
    private suspend fun salvage() {
        for ((id, startedAt) in runs.unfinished()) {
            val events = runs.events(id)
            val tracker = RunTracker.replay(startedAt, events)
            if (tracker.meters < LEAST_KEPT_METERS) {
                runs.delete(id)
                continue
            }
            val endedAt = events.maxOf { it.epochMillis }
            runs.finish(settled(tracker.finished(id, endedAt, runs.offsetOf(id) ?: localUtcOffsetSeconds(startedAt / 1_000.0))))
        }
    }

    private companion object {
        /** How often the screen's time and the GPS's signal are brought up to date when no position has come. */
        const val TICK_MILLIS = 1_000L

        /** What has happened is written at least this often… */
        const val FLUSH_MILLIS = 10_000L

        /** …or once this much has. */
        const val FLUSH_EVENTS = 30

        /** A run cut short by the app stopping is kept only if it got this far. */
        const val LEAST_KEPT_METERS = 50.0

        /** A run that has gone nowhere for this long, or stood paused for it, was forgotten: it ends itself. */
        const val IDLE_END_MILLIS = 30 * 60_000L

        /** Going somewhere is this far in [TRAVEL_WINDOW_MILLIS]: a slow walk, and more than the GPS wanders standing still. */
        const val LEAST_TRAVEL_METERS = 20.0
        const val TRAVEL_WINDOW_MILLIS = 30_000L
    }
}

/** The run being recorded, and what the recorder has to say, for as long as the process lasts. */
internal class LiveRun {
    val lock = Mutex()
    var session: Session? = null
    var salvaged = false
    val recording = MutableStateFlow<Recording?>(null)
    val problem = MutableStateFlow<RecorderProblem?>(null)

    class Session(
        val id: String,
        val tracker: RunTracker,
        val goal: RunGoal?,
        val utcOffsetSeconds: Int,
        var lastFlushAt: Long,
        /** When the phone was last going somewhere. */
        var lastTravelAt: Long,
        /** Whether the run stands paused, for the GPS, which can take it easy meanwhile. */
        val paused: MutableStateFlow<Boolean> = MutableStateFlow(false),
        var ending: Boolean = false,
        val pending: MutableList<RunEvent> = ArrayList(),
        var job: Job? = null,
    )

    companion object {
        val process = LiveRun()
    }
}
