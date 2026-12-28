package com.meticulouscreations.homesafe.fitness.ui

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.DirectionsRun
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Remove
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.meticulouscreations.homesafe.fitness.HeartUiState
import com.meticulouscreations.homesafe.fitness.domain.GoalKind
import com.meticulouscreations.homesafe.fitness.domain.GpsSignal
import com.meticulouscreations.homesafe.fitness.domain.METERS_PER_GOAL_UNIT
import com.meticulouscreations.homesafe.fitness.domain.Recording
import com.meticulouscreations.homesafe.fitness.domain.RunGoal
import com.meticulouscreations.homesafe.fitness.domain.RunMetric
import com.meticulouscreations.homesafe.text.resolve
import com.meticulouscreations.homesafe.ui.handCursor
import com.meticulouscreations.homesafe.weather.data.MapTileSource
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.fitness_dash_duration
import homesafe.shared.generated.resources.fitness_dash_even
import homesafe.shared.generated.resources.fitness_dash_faster
import homesafe.shared.generated.resources.fitness_dash_feature
import homesafe.shared.generated.resources.fitness_dash_free
import homesafe.shared.generated.resources.fitness_dash_heart
import homesafe.shared.generated.resources.fitness_dash_hold
import homesafe.shared.generated.resources.fitness_dash_hold_hint
import homesafe.shared.generated.resources.fitness_dash_less
import homesafe.shared.generated.resources.fitness_dash_lock
import homesafe.shared.generated.resources.fitness_dash_mile
import homesafe.shared.generated.resources.fitness_dash_minutes
import homesafe.shared.generated.resources.fitness_dash_more
import homesafe.shared.generated.resources.fitness_dash_pace
import homesafe.shared.generated.resources.fitness_dash_reached
import homesafe.shared.generated.resources.fitness_dash_slower
import homesafe.shared.generated.resources.fitness_dash_unlock
import homesafe.shared.generated.resources.fitness_dash_zone
import homesafe.shared.generated.resources.fitness_history_none
import homesafe.shared.generated.resources.fitness_run_bpm
import homesafe.shared.generated.resources.fitness_run_discard
import homesafe.shared.generated.resources.fitness_run_discard_confirm
import homesafe.shared.generated.resources.fitness_run_location_refused
import homesafe.shared.generated.resources.fitness_run_open_recording
import homesafe.shared.generated.resources.fitness_run_pause
import homesafe.shared.generated.resources.fitness_run_recording_banner
import homesafe.shared.generated.resources.fitness_run_recording_paused
import homesafe.shared.generated.resources.fitness_run_resume
import homesafe.shared.generated.resources.fitness_run_row_timed
import homesafe.shared.generated.resources.fitness_run_signal_good
import homesafe.shared.generated.resources.fitness_run_signal_lost
import homesafe.shared.generated.resources.fitness_run_signal_searching
import homesafe.shared.generated.resources.fitness_run_start
import homesafe.shared.generated.resources.fitness_run_stat_distance
import homesafe.shared.generated.resources.fitness_run_stat_pace_average
import homesafe.shared.generated.resources.fitness_run_stat_pace_now
import homesafe.shared.generated.resources.fitness_run_stat_time
import kotlinx.coroutines.delay
import org.jetbrains.compose.resources.stringResource
import kotlin.math.abs
import kotlin.time.Clock

/**
 * The clock the run screens tick by, a second at a time. In a preview it stands still at
 * [stillAt], so that what is drawn is the same each time.
 */
@Composable
private fun rememberTicking(stillAt: Long): Long {
    val still = LocalInspectionMode.current
    var now by remember { mutableLongStateOf(if (still) stillAt else Clock.System.now().toEpochMilliseconds()) }
    if (!still) {
        LaunchedEffect(Unit) {
            while (true) {
                now = Clock.System.now().toEpochMilliseconds()
                delay(1_000 - now % 1_000)
            }
        }
    }
    return now
}

/**
 * The way to record a run, at the head of the runs page: a button to start one, or the run being
 * recorded (how far, how long) to go back to. [refused] says the location was refused last time.
 */
@Composable
internal fun RecordRunCard(recording: Recording?, refused: Boolean, onStart: (RunGoal?) -> Unit, onOpen: () -> Unit, modifier: Modifier = Modifier) {
    val colors = FitnessTheme.colors
    val type = FitnessTheme.type
    if (recording == null) {
        Column(modifier) {
            RunGoalPicker(onStart)
            if (refused) {
                Text(stringResource(Res.string.fitness_run_location_refused), style = type.label, color = colors.textMuted, modifier = Modifier.padding(top = 8.dp).testTag("fitness_run_location_refused"))
            }
        }
        return
    }
    val now = rememberTicking(recording.asOfMillis)
    Row(
        modifier
            .fillMaxWidth()
            .clip(FitnessCardShape)
            .background(Brush.horizontalGradient(listOf(colors.run.second.copy(alpha = 0.35f), colors.surface)))
            .border(1.dp, colors.run.first.copy(alpha = 0.6f), FitnessCardShape)
            .clickable(role = Role.Button, onClickLabel = stringResource(Res.string.fitness_run_open_recording), onClick = onOpen)
            .testTag("fitness_run_recording")
            .padding(horizontal = 16.dp, vertical = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.size(10.dp).clip(CircleShape).background(if (recording.paused) colors.textFaint else colors.run.first))
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(
                stringResource(if (recording.paused) Res.string.fitness_run_recording_paused else Res.string.fitness_run_recording_banner),
                style = type.headline,
                color = colors.text,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                stringResource(Res.string.fitness_run_row_timed, RunFormat.distance(recording.meters).resolve(), RunFormat.clock(recording.movingMillisAt(now) / 1_000)),
                style = type.bodyStrong,
                color = colors.textMuted,
                maxLines = 1,
            )
        }
        Icon(Icons.Filled.ChevronRight, contentDescription = null, tint = colors.textFaint, modifier = Modifier.size(22.dp))
    }
}

/**
 * A run being recorded: how long it has been moving, large, as a stopwatch; how far and how fast
 * under it; the route so far; and pausing, going on and finishing. Throwing it away takes a
 * second tap. [recording] is null for the moment between finishing and the page going.
 */
@Composable
internal fun RecordingScreen(
    recording: Recording?,
    padding: PaddingValues,
    tiles: MapTileSource,
    heart: HeartUiState,
    locked: Boolean,
    onLock: (Boolean) -> Unit,
    metric: RunMetric,
    onMetric: (RunMetric) -> Unit,
    onPause: () -> Unit,
    onResume: () -> Unit,
    onFinish: () -> Unit,
    onDiscard: () -> Unit,
    modifier: Modifier = Modifier,
) {
    if (recording == null) {
        Box(modifier.fillMaxSize())
        return
    }
    val colors = FitnessTheme.colors
    val type = FitnessTheme.type
    val now = rememberTicking(recording.asOfMillis)
    var discarding by rememberSaveable(recording.id) { mutableStateOf(false) }
    val mile = recording.lastMile
    val progress = recording.goal?.fraction(recording.meters, recording.movingMillisAt(now))
    Column(
        modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(padding).padding(horizontal = FitnessGutter).testTag("fitness_recording"),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
            SignalLine(recording)
            if (!locked) {
                ChoiceChip(stringResource(Res.string.fitness_dash_lock), false, {
                    onLock(true)
                    discarding = false
                }, Modifier.testTag("fitness_run_lock"), colors.run.first)
            }
        }
        RunDashboard(recording, now, heart, metric, locked, onMetric)
        recording.goal?.let { goal ->
            FitnessCard(Modifier.testTag("fitness_run_goal_status"), padding = 14.dp) {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Text(stringResource(goalLabel(goal.kind)), style = type.bodyStrong, color = colors.textMuted)
                    Text(goalText(goal.kind, goal.target), style = type.bodyStrong, color = colors.text)
                }
                if (progress != null) {
                    Box(Modifier.padding(top = 8.dp).fillMaxWidth().height(6.dp).clip(FitnessCardShape).background(colors.surfaceRaised)) {
                        Box(Modifier.fillMaxWidth(progress.coerceIn(0f, 1f)).height(6.dp).background(colors.run.first))
                    }
                    if (progress >= 1) Text(stringResource(Res.string.fitness_dash_reached), style = type.label, color = colors.run.first)
                } else {
                    recording.paceSeconds?.let { PaceChange(it - goal.target) }
                }
            }
        }
        if (mile != null) {
            Row(Modifier.fillMaxWidth().testTag("fitness_run_mile"), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text(stringResource(Res.string.fitness_dash_mile, mile.number, RunFormat.pace(mile.seconds).resolve()), style = type.bodyStrong, color = colors.run.first)
                mile.change?.let { PaceChange(it) }
            }
        }
        if (locked) {
            HoldAction(stringResource(Res.string.fitness_dash_unlock), { onLock(false) }, "fitness_run_unlock", Modifier.fillMaxWidth())
        } else {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                if (recording.paused) {
                    ForgeButton(stringResource(Res.string.fitness_run_resume), {
                        discarding = false
                        onResume()
                    }, Modifier.weight(1f).testTag("fitness_recording_resume"), colors = colors.run, icon = Icons.Filled.PlayArrow)
                } else {
                    ForgeButton(stringResource(Res.string.fitness_run_pause), onPause, Modifier.weight(1f).testTag("fitness_recording_pause"), colors = colors.run, icon = Icons.Filled.Pause)
                }
                HoldAction(stringResource(Res.string.fitness_dash_hold), onFinish, "fitness_recording_finish", Modifier.weight(1f))
            }
        }
        if (recording.route.size > 1) {
            FitnessCard(Modifier.testTag("fitness_recording_route"), padding = 8.dp) {
                RouteMap(recording.route, tiles, Modifier.fillMaxWidth().height(198.dp), interactive = false)
            }
        }
        if (recording.paused && !locked) {
            GhostButton(
                stringResource(if (discarding) Res.string.fitness_run_discard_confirm else Res.string.fitness_run_discard),
                { if (discarding) onDiscard() else discarding = true },
                Modifier.fillMaxWidth().testTag("fitness_recording_discard"),
                icon = Icons.Filled.Delete,
                tint = colors.danger,
            )
        }
    }
}

private const val HOLD_HINT_MILLIS = 2_400L
private const val MILE_FRESHNESS_MILLIS = 12_000L
private const val MILE_BANNER_MILLIS = 6_000L

@Composable
private fun HoldAction(label: String, onHold: () -> Unit, tag: String, modifier: Modifier = Modifier) {
    val colors = FitnessTheme.colors
    val feedback = LocalHapticFeedback.current
    var hint by remember { mutableStateOf(false) }
    LaunchedEffect(hint) {
        if (hint) {
            delay(HOLD_HINT_MILLIS)
            hint = false
        }
    }
    Column(modifier, horizontalAlignment = Alignment.CenterHorizontally) {
        Box(
            Modifier.testTag(tag).fillMaxWidth().height(56.dp).clip(FitnessCardShape).background(colors.surfaceRaised)
                .handCursor().combinedClickable(
                    role = Role.Button,
                    onLongClickLabel = label,
                    onLongClick = {
                        feedback.performHapticFeedback(HapticFeedbackType.Confirm)
                        onHold()
                    },
                    onClick = { hint = true },
                ),
            contentAlignment = Alignment.Center,
        ) {
            Text(label, style = FitnessTheme.type.bodyStrong, color = colors.text)
        }
        if (hint) Text(stringResource(Res.string.fitness_dash_hold_hint), style = FitnessTheme.type.label, color = colors.textMuted)
    }
}

@Composable
private fun PaceChange(seconds: Int) {
    val text = when {
        seconds == 0 -> stringResource(Res.string.fitness_dash_even)
        else -> stringResource(if (seconds < 0) Res.string.fitness_dash_faster else Res.string.fitness_dash_slower, FitnessFormat.clock(abs(seconds)))
    }
    Text(text, style = FitnessTheme.type.label, color = if (seconds <= 0) FitnessTheme.colors.good else FitnessTheme.colors.amber)
}

/** Whether the GPS is there, as a dot and a word: the run's colour while it is, quieter while it is paused or still looking. */
@Composable
private fun SignalLine(recording: Recording, modifier: Modifier = Modifier) {
    val colors = FitnessTheme.colors
    val (text, dot) = when {
        recording.paused -> Res.string.fitness_run_recording_paused to colors.textFaint
        recording.signal == GpsSignal.SEARCHING -> Res.string.fitness_run_signal_searching to colors.amber
        recording.signal == GpsSignal.LOST -> Res.string.fitness_run_signal_lost to colors.danger
        else -> Res.string.fitness_run_signal_good to colors.run.first
    }
    Row(modifier.testTag("fitness_recording_signal"), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(9.dp).clip(CircleShape).background(dot))
        Spacer(Modifier.width(8.dp))
        Text(stringResource(text), style = FitnessTheme.type.label, color = colors.textMuted)
    }
}

private fun goalLabel(kind: GoalKind) = when (kind) {
    GoalKind.DISTANCE -> Res.string.fitness_run_stat_distance
    GoalKind.DURATION -> Res.string.fitness_dash_duration
    GoalKind.PACE -> Res.string.fitness_dash_pace
}

@Composable
private fun goalText(kind: GoalKind, target: Int): String = when (kind) {
    GoalKind.DISTANCE -> RunFormat.distance(target * METERS_PER_GOAL_UNIT).resolve()
    GoalKind.DURATION -> stringResource(Res.string.fitness_dash_minutes, target)
    GoalKind.PACE -> RunFormat.pace(target).resolve()
}

@Composable
private fun ColumnScope.RunGoalPicker(onStart: (RunGoal?) -> Unit) {
    val colors = FitnessTheme.colors
    var kind by rememberSaveable { mutableStateOf<GoalKind?>(null) }
    val selected = kind
    var target by rememberSaveable(selected) {
        mutableIntStateOf(
            when (selected) {
                GoalKind.PACE -> 540
                GoalKind.DURATION -> 30
                else -> 300
            },
        )
    }
    Row(Modifier.horizontalScroll(rememberScrollState()).padding(bottom = 10.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        ChoiceChip(stringResource(Res.string.fitness_dash_free), selected == null, { kind = null }, Modifier.testTag("fitness_goal_free"), colors.run.first)
        GoalKind.entries.forEach { option ->
            ChoiceChip(stringResource(goalLabel(option)), selected == option, { kind = option }, Modifier.testTag("fitness_goal_${option.name}"), colors.run.first)
        }
    }
    if (selected != null) {
        val step = when (selected) {
            GoalKind.DISTANCE -> 10
            GoalKind.DURATION -> 1
            GoalKind.PACE -> 5
        }
        Row(Modifier.fillMaxWidth().padding(bottom = 12.dp), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
            RoundIconButton(Icons.Filled.Remove, stringResource(Res.string.fitness_dash_less), { target = maxOf(step, target - step) }, Modifier.testTag("fitness_goal_less"))
            Text(goalText(selected, target), style = FitnessTheme.type.title, color = colors.text, modifier = Modifier.testTag("fitness_goal_target"))
            RoundIconButton(Icons.Filled.Add, stringResource(Res.string.fitness_dash_more), { target += step }, Modifier.testTag("fitness_goal_more"))
        }
    }
    ForgeButton(stringResource(Res.string.fitness_run_start), { onStart(selected?.let { RunGoal(it, target) }) }, Modifier.fillMaxWidth().testTag("fitness_run_start"), colors = colors.run, icon = Icons.AutoMirrored.Filled.DirectionsRun)
}

@Composable
private fun RunDashboard(recording: Recording, now: Long, heart: HeartUiState, metric: RunMetric, locked: Boolean, onMetric: (RunMetric) -> Unit) {
    val colors = FitnessTheme.colors
    val type = FitnessTheme.type
    val zone = heart.zone
    val tint = if (zone == null || heart.bpm == null) colors.run.first else colors.zone(zone)
    val fields = mapOf(
        RunMetric.TIME to (RunFormat.clock(recording.movingMillisAt(now) / 1000) to stringResource(Res.string.fitness_run_stat_time)),
        RunMetric.DISTANCE to (RunFormat.distance(recording.meters).resolve() to stringResource(Res.string.fitness_run_stat_distance)),
        RunMetric.PACE to (RunFormat.pace(recording.paceSeconds).resolve() to stringResource(Res.string.fitness_run_stat_pace_now)),
        RunMetric.AVERAGE to (RunFormat.pace(recording.averagePaceSeconds(now)).resolve() to stringResource(Res.string.fitness_run_stat_pace_average)),
        RunMetric.HEART to ((heart.bpm?.let { stringResource(Res.string.fitness_run_bpm, it) } ?: stringResource(Res.string.fitness_history_none)) to stringResource(Res.string.fitness_dash_heart)),
    )
    val (value, label) = fields.getValue(metric)
    Column(
        Modifier.fillMaxWidth().clip(FitnessCardShape).background(colors.surface)
            .background(Brush.radialGradient(listOf(tint.copy(alpha = 0.16f), Color.Transparent)))
            .border(1.dp, tint.copy(alpha = 0.32f), FitnessCardShape).padding(16.dp),
    ) {
        CardLabel(label, color = tint)
        Text(value, style = type.numeral, color = if (recording.paused) colors.textMuted else colors.text, modifier = Modifier.testTag("fitness_recording_" + metric.name.lowercase()))
        if (zone != null && heart.bpm != null) {
            Text(stringResource(Res.string.fitness_dash_zone, zone.number, stringResource(zone.label)), color = tint, style = type.bodyStrong)
        }
        fields.keys.filter { it != metric }.chunked(2).forEach { row ->
            Row(Modifier.fillMaxWidth().padding(top = 10.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                row.forEach { key ->
                    val (number, name) = fields.getValue(key)
                    Column(
                        Modifier.weight(1f).clip(RoundedCornerShape(16.dp)).background(colors.background.copy(alpha = 0.52f))
                            .handCursor().clickable(enabled = !locked, role = Role.Button, onClickLabel = stringResource(Res.string.fitness_dash_feature, name)) { onMetric(key) }
                            .padding(12.dp).testTag("fitness_recording_" + key.name.lowercase()),
                    ) {
                        Text(number, style = type.title.copy(fontSize = 26.sp, lineHeight = 32.sp), color = if (key == RunMetric.HEART) tint else colors.text)
                        Text(name, style = type.label, color = colors.textMuted)
                    }
                }
            }
        }
    }
}

/** One announcement per crossing, including while looking at another page of Fitness. */
@Composable
internal fun RunMilestones(recording: Recording, modifier: Modifier = Modifier) {
    val haptics = LocalHapticFeedback.current
    val mile = recording.lastMile
    val goalMet = (recording.goal?.fraction(recording.meters, recording.movingMillis) ?: 0f) >= 1f
    var announced by rememberSaveable(recording.id) { mutableIntStateOf(mile?.number ?: 0) }
    var reached by rememberSaveable(recording.id) { mutableStateOf(goalMet) }
    var showing by remember(recording.id) { mutableStateOf(false) }
    LaunchedEffect(mile?.number) {
        if (mile != null && mile.number > announced) {
            announced = mile.number
            if (recording.asOfMillis - mile.crossedAtMillis <= MILE_FRESHNESS_MILLIS) {
                haptics.performHapticFeedback(HapticFeedbackType.LongPress)
                showing = true
                delay(MILE_BANNER_MILLIS)
                showing = false
            }
        }
    }
    LaunchedEffect(goalMet) {
        if (!reached && goalMet) {
            reached = true
            haptics.performHapticFeedback(HapticFeedbackType.Confirm)
        }
    }
    AnimatedVisibility(showing && mile != null, modifier) {
        if (mile != null) {
            val colors = FitnessTheme.colors
            Column(
                Modifier.clip(FitnessCardShape).background(colors.surface).border(1.dp, colors.run.first, FitnessCardShape)
                    .padding(horizontal = 22.dp, vertical = 12.dp).testTag("fitness_mile_notice"),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Text(stringResource(Res.string.fitness_dash_mile, mile.number, RunFormat.pace(mile.seconds).resolve()), style = FitnessTheme.type.title, color = colors.run.first)
                mile.change?.let { PaceChange(it) }
            }
        }
    }
}
