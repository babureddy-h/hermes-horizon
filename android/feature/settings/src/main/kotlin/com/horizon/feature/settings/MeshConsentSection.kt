package com.horizon.feature.settings

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.horizon.core.session.DeviceRole
import com.horizon.ui.ThemeRegistry

@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
internal fun MeshConsentSection(viewModel: MeshConsentViewModel = viewModel(factory = MeshConsentViewModel.Factory)) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    if (state.access.role != DeviceRole.OWNER) return
    DisposableEffect(viewModel) {
        onDispose { viewModel.dismiss() }
    }
    Column(
        modifier = Modifier.fillMaxWidth().padding(top = ThemeRegistry.spacing.lg.dp),
        verticalArrangement = Arrangement.spacedBy(ThemeRegistry.spacing.sm.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = TITLE,
                modifier = Modifier.weight(1f),
                color = ThemeRegistry.palette.ink,
                style = ThemeRegistry.typography.bodyLarge,
            )
            Switch(
                checked = state.access.enabled,
                onCheckedChange = viewModel::onToggle,
                enabled = !state.saving,
                modifier = Modifier.semantics { contentDescription = DESC_SWITCH },
            )
        }
        Text(
            text = EXPLANATION,
            color = ThemeRegistry.palette.inkMuted,
            style = ThemeRegistry.typography.bodyMedium,
        )
        if (state.saveFailed) {
            Text(
                text = "Couldn’t save remote access settings.",
                color = ThemeRegistry.palette.danger,
                style = ThemeRegistry.typography.bodyMedium,
            )
        }
    }
    if (state.confirming) MeshConfirmationDialog(viewModel::enableConfirmed, viewModel::dismiss)
}

@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
private fun MeshConfirmationDialog(
    onAllow: () -> Unit,
    onCancel: () -> Unit,
) {
    AlertDialog(
        onDismissRequest = onCancel,
        title = { Text(TITLE, style = ThemeRegistry.typography.bodyLarge) },
        text = { Text(CONFIRMATION, style = ThemeRegistry.typography.bodyMedium) },
        confirmButton = {
            TextButton(onClick = onAllow) { Text("Allow", style = ThemeRegistry.typography.bodyMedium) }
        },
        dismissButton = {
            TextButton(onClick = onCancel) { Text("Cancel", style = ThemeRegistry.typography.bodyMedium) }
        },
    )
}

private const val TITLE = "Remote access (private mesh)"
private const val EXPLANATION =
    "Remote access is off by default. While it’s off, only devices on your local network can reach this Mac. " +
        "When it’s on, your own devices can reach it over an encrypted private network (Tailscale or WireGuard). " +
        "Your Mac is never exposed to the public internet. You can turn this off at any time."
private const val CONFIRMATION = "Allow remote access to this Mac from your own devices over a private mesh network?"
private const val DESC_SWITCH = "horizon_mesh_access_switch"
