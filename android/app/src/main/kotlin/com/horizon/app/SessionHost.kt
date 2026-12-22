package com.horizon.app

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.horizon.core.session.SessionController
import com.horizon.core.session.SessionState
import com.horizon.feature.onboarding.SetupScreen
import com.horizon.feature.settings.HostEditScreen
import com.horizon.ui.CardSurface
import com.horizon.ui.PrimaryButton
import com.horizon.ui.ThemeRegistry
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch

/** Routes on [SessionController.state]: preparing, first-run setup, paired home or lockout. */
@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
fun SessionHost(controller: SessionController) {
    val state by controller.state.collectAsStateWithLifecycle()
    when (state) {
        SessionState.UNKNOWN -> StatusPlaceholder(text = PREPARING_TEXT, tag = DESC_PREPARING)
        SessionState.UNPAIRED -> SetupScreen()
        SessionState.PAIRED -> PairedHome(controller)
        SessionState.LOCKED_OUT -> StatusPlaceholder(text = LOCKED_OUT_TEXT, tag = DESC_LOCKED_OUT)
    }
}

@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
private fun StatusPlaceholder(
    text: String,
    tag: String,
) {
    Box(
        modifier =
            Modifier
                .fillMaxSize()
                .background(ThemeRegistry.colorScheme.background)
                .padding(ThemeRegistry.lockScreenPadding)
                .semantics { contentDescription = tag },
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = text,
            style = ThemeRegistry.typography.bodyLarge,
            color = ThemeRegistry.palette.inkMuted,
        )
    }
}

/** Paired landing: shows the host and toggles between the home card and the host editor. */
@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
private fun PairedHome(controller: SessionController) {
    var editing by remember { mutableStateOf(false) }
    if (editing) {
        HostEditScreen(onDone = { editing = false })
    } else {
        PairedHomeBody(controller = controller, onEdit = { editing = true })
    }
}

@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
private fun PairedHomeBody(
    controller: SessionController,
    onEdit: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    Box(
        modifier =
            Modifier
                .fillMaxSize()
                .background(ThemeRegistry.colorScheme.background)
                .padding(ThemeRegistry.lockScreenPadding)
                .semantics { contentDescription = DESC_UNLOCKED },
        contentAlignment = Alignment.Center,
    ) {
        CardSurface(
            modifier =
                Modifier
                    .fillMaxWidth()
                    .widthIn(max = ThemeRegistry.maxCardWidth)
                    .semantics { contentDescription = DESC_PAIRED_HOME },
        ) {
            Column(
                modifier = Modifier.fillMaxWidth(),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center,
            ) {
                Text(
                    text = PAIRED_TITLE,
                    style = ThemeRegistry.typography.headlineLarge,
                    color = ThemeRegistry.palette.ink,
                )
                Spacer(modifier = Modifier.height(ThemeRegistry.spacing.sm.dp))
                Text(
                    text = controller.knownHostOrNull().orEmpty(),
                    style = ThemeRegistry.typography.bodyLarge,
                    color = ThemeRegistry.palette.inkMuted,
                )
                Spacer(modifier = Modifier.height(ThemeRegistry.spacing.xl.dp))
                PrimaryButton(
                    label = EDIT_LABEL,
                    onClick = onEdit,
                    modifier =
                        Modifier
                            .fillMaxWidth()
                            .semantics { contentDescription = DESC_EDIT },
                )
                Spacer(modifier = Modifier.height(ThemeRegistry.spacing.sm.dp))
                PrimaryButton(
                    label = REMOVE_LABEL,
                    onClick = { scope.launch(Dispatchers.IO) { controller.forget() } },
                    modifier =
                        Modifier
                            .fillMaxWidth()
                            .semantics { contentDescription = DESC_REMOVE },
                )
            }
        }
    }
}

private const val PREPARING_TEXT = "Preparing…"
private const val LOCKED_OUT_TEXT = "Locked out — secure re-entry arrives in a later step"
private const val PAIRED_TITLE = "Connected"
private const val EDIT_LABEL = "Edit Mac address"
private const val REMOVE_LABEL = "Remove credentials"
private const val DESC_UNLOCKED = "horizon_unlocked"
private const val DESC_PAIRED_HOME = "horizon_paired_home"
private const val DESC_EDIT = "horizon_settings_edit_button"
private const val DESC_REMOVE = "horizon_remove_credentials_button"
private const val DESC_PREPARING = "horizon_session_preparing"
private const val DESC_LOCKED_OUT = "horizon_session_locked_out"
