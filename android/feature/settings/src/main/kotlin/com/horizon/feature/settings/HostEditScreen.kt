package com.horizon.feature.settings

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.disabled
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.horizon.ui.CardSurface
import com.horizon.ui.PrimaryButton
import com.horizon.ui.TextFieldStyle
import com.horizon.ui.ThemeRegistry

@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
fun HostEditScreen(
    onDone: () -> Unit,
    viewModel: HostEditViewModel = viewModel(factory = HostEditViewModel.Factory),
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    HostEditContent(
        state = state,
        onHostChange = viewModel::onHostChange,
        onSave = viewModel::save,
        onDone = onDone,
    )
}

@Suppress("FunctionNaming", "ktlint:standard:function-naming", "LongMethod")
@Composable
fun HostEditContent(
    state: HostEditUiState,
    onHostChange: (String) -> Unit,
    onSave: () -> Unit,
    onDone: () -> Unit,
) {
    // PrimaryButton (:core:ui) has no enabled flag; disable via click gate, alpha and semantics.
    val saveEnabled = state.canSave && !state.busy
    Box(
        modifier =
            Modifier
                .fillMaxSize()
                .background(ThemeRegistry.colorScheme.background)
                .padding(ThemeRegistry.lockScreenPadding)
                .imePadding()
                .semantics { contentDescription = DESC_SCREEN },
        contentAlignment = Alignment.Center,
    ) {
        CardSurface(
            modifier =
                Modifier
                    .fillMaxWidth()
                    .widthIn(max = ThemeRegistry.maxCardWidth),
        ) {
            Column(
                modifier = Modifier.fillMaxWidth().verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.Center,
            ) {
                Text(
                    text = TITLE,
                    style = ThemeRegistry.typography.headlineLarge,
                    color = ThemeRegistry.palette.ink,
                )
                Spacer(modifier = Modifier.height(ThemeRegistry.spacing.sm.dp))
                Text(
                    text = INTRO,
                    style = ThemeRegistry.typography.bodyMedium,
                    color = ThemeRegistry.palette.inkMuted,
                )
                Spacer(modifier = Modifier.height(ThemeRegistry.spacing.lg.dp))
                OutlinedTextField(
                    value = state.host,
                    onValueChange = onHostChange,
                    modifier =
                        Modifier
                            .fillMaxWidth()
                            .heightIn(min = ThemeRegistry.fieldHeight)
                            .semantics { contentDescription = DESC_HOST },
                    label = { Text(HOST_LABEL) },
                    placeholder = { Text(HOST_PLACEHOLDER) },
                    isError = state.hostError != null,
                    supportingText = state.hostError?.let { error -> { Text(error) } },
                    singleLine = true,
                    shape = ThemeRegistry.fieldShape,
                    colors = TextFieldStyle.colors(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Done),
                )
                Spacer(modifier = Modifier.height(ThemeRegistry.spacing.lg.dp))
                PrimaryButton(
                    label = SAVE_LABEL,
                    onClick = { if (saveEnabled) onSave() },
                    modifier =
                        Modifier
                            .fillMaxWidth()
                            .alpha(if (saveEnabled) 1f else DISABLED_ALPHA)
                            .semantics {
                                contentDescription = DESC_SAVE
                                if (!saveEnabled) disabled()
                            },
                )
                Spacer(modifier = Modifier.height(ThemeRegistry.spacing.sm.dp))
                PrimaryButton(
                    label = DONE_LABEL,
                    onClick = onDone,
                    modifier =
                        Modifier
                            .fillMaxWidth()
                            .semantics { contentDescription = DESC_DONE },
                )
                state.statusText?.let { status ->
                    Spacer(modifier = Modifier.height(ThemeRegistry.spacing.md.dp))
                    Text(
                        text = status,
                        style = ThemeRegistry.typography.bodyMedium,
                        color =
                            if (state.statusIsError) {
                                ThemeRegistry.palette.danger
                            } else {
                                ThemeRegistry.palette.inkMuted
                            },
                    )
                }
            }
        }
    }
}

private const val TITLE = "Mac address"
private const val INTRO =
    "Change the address of your Mac. Current port: ${HostEditViewModel.PORT_HINT} unless you add one after a colon."
private const val HOST_LABEL = "Mac address"
private const val HOST_PLACEHOLDER = "192.168.1.10:${HostEditViewModel.PORT_HINT}"
private const val SAVE_LABEL = "Save address"
private const val DONE_LABEL = "Done"
private const val DESC_SCREEN = "horizon_settings_screen"
private const val DESC_HOST = "horizon_settings_host_field"
private const val DESC_SAVE = "horizon_settings_save_button"
private const val DESC_DONE = "horizon_settings_done_button"
private const val DISABLED_ALPHA = 0.4f
