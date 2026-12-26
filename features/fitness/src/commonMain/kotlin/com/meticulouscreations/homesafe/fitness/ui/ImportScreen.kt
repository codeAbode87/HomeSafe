package com.meticulouscreations.homesafe.fitness.ui

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.ContentPaste
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.meticulouscreations.homesafe.fitness.ImportState
import com.meticulouscreations.homesafe.fitness.domain.BodyPart
import com.meticulouscreations.homesafe.fitness.domain.ImportedExercise
import com.meticulouscreations.homesafe.fitness.domain.LogMerge
import com.meticulouscreations.homesafe.text.resolve
import com.meticulouscreations.homesafe.ui.handCursor
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.common_cancel
import homesafe.shared.generated.resources.fitness_copy_archiving
import homesafe.shared.generated.resources.fitness_copy_body
import homesafe.shared.generated.resources.fitness_copy_caption
import homesafe.shared.generated.resources.fitness_copy_changed_exercises
import homesafe.shared.generated.resources.fitness_copy_checking
import homesafe.shared.generated.resources.fitness_copy_new_exercises
import homesafe.shared.generated.resources.fitness_copy_original
import homesafe.shared.generated.resources.fitness_copy_phases
import homesafe.shared.generated.resources.fitness_copy_sets
import homesafe.shared.generated.resources.fitness_copy_title
import homesafe.shared.generated.resources.fitness_copy_unreadable
import homesafe.shared.generated.resources.fitness_copy_updated
import homesafe.shared.generated.resources.fitness_copy_updating
import homesafe.shared.generated.resources.fitness_copy_weigh_ins
import homesafe.shared.generated.resources.fitness_copy_workouts
import homesafe.shared.generated.resources.fitness_import_auto
import homesafe.shared.generated.resources.fitness_import_body
import homesafe.shared.generated.resources.fitness_import_clipboard_empty
import homesafe.shared.generated.resources.fitness_import_confirm
import homesafe.shared.generated.resources.fitness_import_done
import homesafe.shared.generated.resources.fitness_import_done_button
import homesafe.shared.generated.resources.fitness_import_done_more
import homesafe.shared.generated.resources.fitness_import_hint
import homesafe.shared.generated.resources.fitness_import_nothing_new
import homesafe.shared.generated.resources.fitness_import_paste
import homesafe.shared.generated.resources.fitness_import_preview
import homesafe.shared.generated.resources.fitness_import_row_detail
import homesafe.shared.generated.resources.fitness_import_row_known
import homesafe.shared.generated.resources.fitness_import_row_new
import homesafe.shared.generated.resources.fitness_import_row_sets
import homesafe.shared.generated.resources.fitness_import_shelf
import homesafe.shared.generated.resources.fitness_import_skipped
import homesafe.shared.generated.resources.fitness_import_skipped_more
import homesafe.shared.generated.resources.fitness_import_summary
import homesafe.shared.generated.resources.fitness_import_unread
import org.jetbrains.compose.resources.pluralStringResource
import org.jetbrains.compose.resources.stringResource

/**
 * Bringing the notes in. Paste a note (or several, one after another) and the page shows, as it
 * is typed, what it reads there: each exercise, its shelf and how many sets it found, and any
 * line it could make nothing of. Nothing is saved until Import is pressed, and pressing it twice
 * adds nothing twice.
 *
 * A copy of a whole log, sent from another install of the app, comes in by the same door. The
 * page keeps a manual paste in its editor. Shares and clipboard imports can skip laying out a whole log.
 */
@Composable
internal fun ImportScreen(
    import: ImportState,
    loaded: Boolean,
    padding: PaddingValues,
    onText: (String) -> Unit,
    onPart: (BodyPart?) -> Unit,
    onConfirm: () -> Unit,
    onDone: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = FitnessTheme.colors
    val type = FitnessTheme.type
    var editing by remember { mutableStateOf(false) }
    val focus = LocalFocusManager.current
    val copy = import.logCopy
    LaunchedEffect(copy != null, import.importedExercises) {
        if (copy != null) focus.clearFocus()
        if (import.importedExercises != null) editing = false
    }
    // A scrolled editor must not leave the top of the review or the receipt off screen.
    val scroll = key(import.logCopy != null, import.importedExercises != null) { rememberScrollState() }
    Column(
        modifier.fillMaxSize().verticalScroll(scroll).padding(padding).padding(horizontal = FitnessGutter).testTag("fitness_import"),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        val imported = import.importedExercises
        if (imported != null) {
            FitnessCard(Modifier.testTag("fitness_import_done")) {
                Icon(Icons.Filled.CheckCircle, contentDescription = null, tint = colors.good, modifier = Modifier.size(36.dp))
                Spacer(Modifier.height(10.dp))
                if (import.changedExercises > 0) {
                    Text(pluralStringResource(Res.plurals.fitness_copy_updated, import.changedExercises, import.changedExercises), style = type.title, color = colors.text)
                }
                if (import.changedExercises == 0 || imported > 0 || import.importedSets > 0) {
                    Text(
                        stringResource(
                            Res.string.fitness_import_done,
                            pluralStringResource(Res.plurals.fitness_import_row_new, imported, imported),
                            pluralStringResource(Res.plurals.fitness_import_row_sets, import.importedSets, import.importedSets),
                        ),
                        style = type.title,
                        color = colors.text,
                    )
                }
                Text(stringResource(Res.string.fitness_import_done_more), style = type.body, color = colors.textMuted, modifier = Modifier.padding(top = 6.dp))
                Spacer(Modifier.height(14.dp))
                ForgeButton(stringResource(Res.string.fitness_import_done_button), onDone, Modifier.fillMaxWidth().testTag("fitness_import_done_button"), icon = Icons.Filled.Check)
            }
        }
        if (copy == null) {
            Text(stringResource(Res.string.fitness_import_body), style = type.body, color = colors.textMuted)
            if (import.text.isBlank() || import.copyUnreadable) {
                PasteImportButton {
                    editing = false
                    onText(it)
                }
            }
        }
        if (copy == null || editing) {
            FitnessTextField(
                import.text,
                {
                    editing = true
                    onText(it)
                },
                stringResource(Res.string.fitness_import_hint),
                Modifier.fillMaxWidth().heightIn(min = 100.dp, max = if (copy == null) 320.dp else 140.dp).testTag("fitness_import_text"),
                singleLine = false,
                minLines = if (copy == null) 7 else 3,
            )
        } else {
            GhostButton(
                stringResource(Res.string.fitness_copy_original),
                { editing = true },
                Modifier.fillMaxWidth().handCursor().testTag("fitness_import_original"),
            )
        }
        if (copy != null) {
            // The first read can still be in flight when Android shares text into a cold app.
            if (loaded) {
                CopyCard(copy.merge, onConfirm, onDone)
            } else {
                Text(stringResource(Res.string.fitness_copy_checking), style = type.body, color = colors.textMuted)
            }
            return@Column
        }
        if (import.copyUnreadable) {
            FitnessCard(Modifier.testTag("fitness_import_copy_unreadable")) {
                Text(stringResource(Res.string.fitness_copy_unreadable), style = type.body, color = colors.amber)
            }
            return@Column
        }
        CardLabel(stringResource(Res.string.fitness_import_shelf))
        Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            ChoiceChip(stringResource(Res.string.fitness_import_auto), import.part == null, { onPart(null) })
            BodyPart.entries.forEach { part -> ChoiceChip(stringResource(part.label), import.part == part, { onPart(part) }) }
        }

        val plan = import.plan ?: return@Column
        FitnessCard(Modifier.testTag("fitness_import_preview"), title = stringResource(Res.string.fitness_import_preview)) {
            Text(
                if (plan.isEmpty) {
                    stringResource(if (plan.exercises.isEmpty()) Res.string.fitness_import_unread else Res.string.fitness_import_nothing_new)
                } else {
                    stringResource(
                        Res.string.fitness_import_summary,
                        pluralStringResource(Res.plurals.fitness_import_row_new, plan.newExercises, plan.newExercises),
                        pluralStringResource(Res.plurals.fitness_import_row_sets, plan.newSets, plan.newSets),
                    )
                },
                style = type.headline,
                color = colors.text,
            )
            if (!plan.isEmpty) {
                Spacer(Modifier.height(12.dp))
                ForgeButton(stringResource(Res.string.fitness_import_confirm), onConfirm, Modifier.fillMaxWidth().testTag("fitness_import_confirm"), icon = Icons.Filled.Check)
            }
            Spacer(Modifier.height(6.dp))
            plan.exercises.forEach { PlannedRow(it) }
            if (plan.skipped.isNotEmpty()) {
                Spacer(Modifier.height(12.dp))
                CardLabel(stringResource(Res.string.fitness_import_skipped), color = colors.amber)
                plan.skipped.take(SKIPPED_SHOWN).forEach { line ->
                    Text(line, style = type.label, color = colors.textMuted, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 4.dp))
                }
                val more = plan.skipped.size - SKIPPED_SHOWN
                if (more > 0) {
                    Text(
                        pluralStringResource(Res.plurals.fitness_import_skipped_more, more, more),
                        style = type.label,
                        color = colors.amber,
                        modifier = Modifier.padding(top = 6.dp).testTag("fitness_import_skipped_more"),
                    )
                }
            }
        }
    }
}

/** Read only on a tap. A full log can go directly to review without starting a keyboard session. */
@Composable
private fun ColumnScope.PasteImportButton(onText: (String) -> Unit) {
    val clipboard = LocalClipboardManager.current
    val focus = LocalFocusManager.current
    var empty by remember { mutableStateOf(false) }
    GhostButton(
        stringResource(Res.string.fitness_import_paste),
        {
            val text = clipboard.getText()?.text
            empty = text.isNullOrBlank()
            if (!text.isNullOrBlank()) {
                focus.clearFocus()
                onText(text)
            }
        },
        Modifier.fillMaxWidth().handCursor().testTag("fitness_import_paste"),
        icon = Icons.Filled.ContentPaste,
        tint = FitnessTheme.colors.ember,
    )
    if (empty) Text(stringResource(Res.string.fitness_import_clipboard_empty), style = FitnessTheme.type.label, color = FitnessTheme.colors.amber)
}

/**
 * A copy of a log, waiting to be brought in: how much of each thing it holds that the log here
 * hasn't got, a count to a line. Nothing is saved until Import is pressed; Cancel puts it down.
 */
@Composable
private fun CopyCard(merge: LogMerge, onConfirm: () -> Unit, onCancel: () -> Unit) {
    val colors = FitnessTheme.colors
    val type = FitnessTheme.type
    FitnessCard(Modifier.testTag("fitness_import_copy"), title = stringResource(Res.string.fitness_copy_title)) {
        if (merge.isEmpty) {
            Text(stringResource(Res.string.fitness_import_nothing_new), style = type.headline, color = colors.text)
        } else {
            Text(stringResource(Res.string.fitness_copy_body), style = type.body, color = colors.textMuted)
            Spacer(Modifier.height(6.dp))
            CopyRow(stringResource(Res.string.fitness_copy_new_exercises), merge.newExercises)
            CopyRow(stringResource(Res.string.fitness_copy_changed_exercises), merge.changedExercises)
            if (merge.newExercises == 0 && merge.changedExercises in 1..5) {
                for (exercise in merge.exercises) {
                    val detail = if (exercise.archived) {
                        stringResource(Res.string.fitness_copy_archiving, exercise.name)
                    } else {
                        stringResource(Res.string.fitness_copy_updating, exercise.name, stringResource(exercise.bodyPart.label))
                    }
                    Text(detail, style = type.label, color = colors.textMuted, modifier = Modifier.padding(top = 6.dp))
                }
            }
            CopyRow(stringResource(Res.string.fitness_copy_sets), merge.sets.size)
            CopyRow(stringResource(Res.string.fitness_copy_workouts), merge.workouts.size)
            CopyRow(stringResource(Res.string.fitness_copy_phases), merge.phases.size)
            CopyRow(stringResource(Res.string.fitness_copy_weigh_ins), merge.bodyweights.size)
            Spacer(Modifier.height(14.dp))
            ForgeButton(stringResource(Res.string.fitness_import_confirm), onConfirm, Modifier.fillMaxWidth().testTag("fitness_import_confirm"), icon = Icons.Filled.Check)
            Text(stringResource(Res.string.fitness_copy_caption), style = type.label, color = colors.textFaint, modifier = Modifier.padding(top = 10.dp))
        }
        Spacer(Modifier.height(10.dp))
        GhostButton(stringResource(Res.string.common_cancel), onCancel, Modifier.fillMaxWidth().testTag("fitness_import_copy_cancel"), tint = colors.textMuted)
    }
}

/** One line of a copy's card: what, and how many. A thing there is none of has no line. */
@Composable
private fun CopyRow(label: String, count: Int) {
    if (count == 0) return
    Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(label, style = FitnessTheme.type.bodyStrong, color = FitnessTheme.colors.text, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
        Spacer(Modifier.width(10.dp))
        Text(count.toString(), style = FitnessTheme.type.bodyStrong, color = FitnessTheme.colors.good, maxLines = 1)
    }
}

/** How many unread lines the preview lists before it gives the rest as a count. */
private const val SKIPPED_SHOWN = 12

/** An exercise the notes hold: its name and shelf, the heaviest rung read for it, and how much of it is new. */
@Composable
private fun PlannedRow(item: ImportedExercise) {
    val colors = FitnessTheme.colors
    val type = FitnessTheme.type
    val exercise = item.exercise
    Row(Modifier.fillMaxWidth().padding(top = 10.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(exercise.name, style = type.bodyStrong, color = if (item.isNew || item.sets.isNotEmpty()) colors.text else colors.textFaint, maxLines = 1, overflow = TextOverflow.Ellipsis)
            val top = item.sets.maxWithOrNull(compareBy({ it.weight }, { it.reps }))
            Text(
                top?.let { stringResource(Res.string.fitness_import_row_detail, stringResource(exercise.bodyPart.label), FitnessFormat.set(exercise.loadKind, it.weight, it.reps).resolve()) }
                    ?: stringResource(exercise.bodyPart.label),
                style = type.label,
                color = colors.textFaint,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        Spacer(Modifier.width(10.dp))
        Text(
            if (item.sets.isEmpty() && !item.isNew) {
                stringResource(Res.string.fitness_import_row_known)
            } else {
                pluralStringResource(Res.plurals.fitness_import_row_sets, item.sets.size, item.sets.size)
            },
            style = type.label,
            color = if (item.sets.isEmpty() && !item.isNew) colors.textFaint else colors.good,
            maxLines = 1,
        )
    }
}
