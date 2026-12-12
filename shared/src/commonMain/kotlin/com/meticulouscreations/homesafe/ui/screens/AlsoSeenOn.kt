package com.meticulouscreations.homesafe.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Videocam
import androidx.compose.material3.AssistChip
import androidx.compose.material3.AssistChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.meticulouscreations.homesafe.domain.model.cameraDisplayName
import com.meticulouscreations.homesafe.ui.handCursor
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.moments_also_seen_on
import homesafe.shared.generated.resources.moments_also_seen_on_switch
import org.jetbrains.compose.resources.stringResource

/**
 * On a camera's page opened from a person's visit across linked cameras (the yard, then the
 * door): the visit's other cameras, in the order they were walked, each a chip that switches the
 * page to it at the instant on screen. Nothing when the visit was on [cameraName] alone.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun AlsoSeenOn(cameraName: String, visitCameras: List<String>, onSwitch: (String) -> Unit, modifier: Modifier = Modifier) {
    val others = visitCameras.filter { it != cameraName }
    if (others.isEmpty()) return
    Column(modifier = modifier, verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(
            text = stringResource(Res.string.moments_also_seen_on),
            style = MaterialTheme.typography.labelLarge,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            others.forEach { camera ->
                val name = cameraDisplayName(camera)
                val switchLabel = stringResource(Res.string.moments_also_seen_on_switch, name)
                AssistChip(
                    onClick = { onSwitch(camera) },
                    label = { Text(name) },
                    leadingIcon = {
                        Icon(imageVector = Icons.Filled.Videocam, contentDescription = null, modifier = Modifier.size(AssistChipDefaults.IconSize))
                    },
                    modifier = Modifier.handCursor().semantics { contentDescription = switchLabel },
                )
            }
        }
    }
}
