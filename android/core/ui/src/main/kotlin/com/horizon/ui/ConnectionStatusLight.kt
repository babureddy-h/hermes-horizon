package com.horizon.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp

/** Persistent dot and text showing the live gateway status (S06 #14, R-004). */
@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
fun ConnectionStatusLight(
    state: ConnectionLightState,
    modifier: Modifier = Modifier,
) {
    val palette = ThemeRegistry.palette
    val (dotColor, label) =
        when (state) {
            ConnectionLightState.CHECKING -> palette.inkMuted to CHECKING_LABEL
            ConnectionLightState.CONNECTED -> palette.success to CONNECTED_LABEL
            ConnectionLightState.UNSTABLE -> palette.warning to UNSTABLE_LABEL
            ConnectionLightState.OFFLINE -> palette.danger to OFFLINE_LABEL
        }

    Row(
        modifier = modifier.semantics { contentDescription = STATUS_DESCRIPTION },
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(ThemeRegistry.spacing.sm.dp),
    ) {
        Box(
            modifier =
                Modifier
                    .size(ThemeRegistry.spacing.sm.dp)
                    .clip(CircleShape)
                    .background(dotColor)
                    .testTag("horizon_status_${state.name.lowercase()}"),
        )
        Text(
            text = label,
            style = ThemeRegistry.typography.labelLarge,
            color = if (state == ConnectionLightState.CHECKING) palette.inkMuted else palette.ink,
        )
    }
}

private const val STATUS_DESCRIPTION = "horizon_status_light"
private const val CHECKING_LABEL = "Checking connection…"
private const val CONNECTED_LABEL = "Connected"
private const val UNSTABLE_LABEL = "Reconnecting…"
private const val OFFLINE_LABEL = "Offline"
