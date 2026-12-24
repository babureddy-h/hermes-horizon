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
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.disabled
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.horizon.core.network.ConnectionTestResult
import com.horizon.ui.CardSurface
import com.horizon.ui.PrimaryButton
import com.horizon.ui.TextFieldStyle
import com.horizon.ui.ThemeRegistry

@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
fun HostEditScreen(
    onDone: () -> Unit,
    showMeshConsent: Boolean = true,
    viewModel: HostEditViewModel = viewModel(factory = HostEditViewModel.Factory),
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    HostEditContent(
        state = state,
        onHostChange = viewModel::onHostChange,
        onSave = viewModel::save,
        onTestConnection = viewModel::testConnection,
        onDone = onDone,
        meshSection = { if (showMeshConsent) MeshConsentSection() },
    )
}

@Suppress("FunctionNaming", "ktlint:standard:function-naming", "LongMethod", "LongParameterList")
@Composable
fun HostEditContent(
    state: HostEditUiState,
    onHostChange: (String) -> Unit,
    onSave: () -> Unit,
    onTestConnection: () -> Unit,
    onDone: () -> Unit,
    meshSection: @Composable () -> Unit = {},
) {
    // PrimaryButton (:core:ui) has no enabled flag; disable via click gate, alpha and semantics.
    val actionInProgress = state.busy || state.testing
    val saveEnabled = state.canSave && !actionInProgress
    val testEnabled = state.canTest && !actionInProgress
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
                    label = TEST_LABEL,
                    onClick = { if (testEnabled) onTestConnection() },
                    modifier =
                        Modifier
                            .fillMaxWidth()
                            .alpha(if (testEnabled) 1f else DISABLED_ALPHA)
                            .semantics {
                                contentDescription = DESC_TEST
                                if (!testEnabled) disabled()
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
                HostEditFeedback(state)
                meshSection()
            }
        }
    }
}

@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
private fun HostEditFeedback(state: HostEditUiState) {
    val palette = ThemeRegistry.palette
    state.statusText?.let { status ->
        Spacer(modifier = Modifier.height(ThemeRegistry.spacing.md.dp))
        Text(
            text = status,
            style = ThemeRegistry.typography.bodyMedium,
            color = if (state.statusIsError) palette.danger else palette.inkMuted,
        )
    }
    if (state.testing) {
        Spacer(modifier = Modifier.height(ThemeRegistry.spacing.md.dp))
        Text(
            text = TESTING_TEXT,
            color = palette.inkMuted,
            style = ThemeRegistry.typography.bodyMedium,
        )
    }
    state.testResult?.let { result ->
        Spacer(modifier = Modifier.height(ThemeRegistry.spacing.md.dp))
        ConnectionTestPanel(result)
    }
}

@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
private fun ConnectionTestPanel(result: ConnectionTestResult) {
    val report = result.report
    val palette = ThemeRegistry.palette
    Column(
        modifier =
            Modifier
                .fillMaxWidth()
                .clip(ThemeRegistry.fieldShape)
                .background(if (report == null) palette.successContainer else palette.dangerContainer)
                .padding(ThemeRegistry.spacing.md.dp)
                .semantics { contentDescription = DESC_TEST_RESULT },
        verticalArrangement = Arrangement.spacedBy(ThemeRegistry.spacing.xs.dp),
    ) {
        Text(
            text = report?.message ?: HEALTHY_TEXT,
            style = ThemeRegistry.typography.bodyMedium,
            color = if (report == null) palette.ink else palette.danger,
        )
        report?.steps?.forEach { step ->
            Text(
                text = STEP_PREFIX + step,
                style = ThemeRegistry.typography.bodyMedium,
                color = palette.ink,
            )
        }
    }
}

private const val TITLE = "Mac address"
private const val INTRO =
    "Change the address of your Mac. Current port: ${HostEditViewModel.PORT_HINT} unless you add one after a colon."
private const val HOST_LABEL = "Mac address"
private const val HOST_PLACEHOLDER = "192.168.1.10:${HostEditViewModel.PORT_HINT}"
private const val SAVE_LABEL = "Save address"
private const val TEST_LABEL = "Test connection"
private const val TESTING_TEXT = "Testing the saved address…"
private const val HEALTHY_TEXT = "Connection is healthy."
private const val STEP_PREFIX = "• "
private const val DESC_TEST = "horizon_connection_test_button"
private const val DESC_TEST_RESULT = "horizon_connection_test_result"
private const val DONE_LABEL = "Done"
private const val DESC_SCREEN = "horizon_settings_screen"
private const val DESC_HOST = "horizon_settings_host_field"
private const val DESC_SAVE = "horizon_settings_save_button"
private const val DESC_DONE = "horizon_settings_done_button"
private const val DISABLED_ALPHA = 0.4f
