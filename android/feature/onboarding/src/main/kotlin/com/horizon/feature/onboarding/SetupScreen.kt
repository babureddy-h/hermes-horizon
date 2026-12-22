package com.horizon.feature.onboarding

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
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.horizon.ui.CardSurface
import com.horizon.ui.PrimaryButton
import com.horizon.ui.TextFieldStyle
import com.horizon.ui.ThemeRegistry

@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
fun SetupScreen(viewModel: SetupViewModel = viewModel(factory = SetupViewModel.Factory)) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    SetupContent(
        state = state,
        onHostChange = viewModel::onHostChange,
        onTokenChange = viewModel::onTokenChange,
        onVerify = viewModel::verifyConnection,
        onSave = viewModel::save,
    )
}

/** Presentation variants of [SetupContent]; defaults are the first-run setup look. */
data class SetupChrome(
    val banner: String? = null,
    val screenTag: String = DESC_SCREEN,
    val saveLabel: String = SAVE_LABEL,
    val saveTag: String = DESC_SAVE,
    val extraActions: (@Composable () -> Unit)? = null,
)

@Suppress("FunctionNaming", "ktlint:standard:function-naming", "LongMethod", "LongParameterList")
@Composable
fun SetupContent(
    state: SetupUiState,
    onHostChange: (String) -> Unit,
    onTokenChange: (String) -> Unit,
    onVerify: () -> Unit,
    onSave: () -> Unit,
    chrome: SetupChrome = SetupChrome(),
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
                .semantics { contentDescription = chrome.screenTag },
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
                chrome.banner?.let { banner ->
                    Spacer(modifier = Modifier.height(ThemeRegistry.spacing.md.dp))
                    Text(
                        text = banner,
                        style = ThemeRegistry.typography.bodyMedium,
                        color = ThemeRegistry.palette.danger,
                    )
                }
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
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Next),
                )
                Spacer(modifier = Modifier.height(ThemeRegistry.spacing.md.dp))
                OutlinedTextField(
                    value = state.token,
                    onValueChange = onTokenChange,
                    modifier =
                        Modifier
                            .fillMaxWidth()
                            .heightIn(min = ThemeRegistry.fieldHeight)
                            .semantics { contentDescription = DESC_KEY_FIELD },
                    label = { Text(TOKEN_LABEL) },
                    isError = state.tokenError != null,
                    supportingText = state.tokenError?.let { error -> { Text(error) } },
                    singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    shape = ThemeRegistry.fieldShape,
                    colors = TextFieldStyle.colors(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Done),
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
                Spacer(modifier = Modifier.height(ThemeRegistry.spacing.lg.dp))
                PrimaryButton(
                    label = VERIFY_LABEL,
                    onClick = onVerify,
                    modifier =
                        Modifier
                            .fillMaxWidth()
                            .semantics { contentDescription = DESC_VERIFY },
                )
                Spacer(modifier = Modifier.height(ThemeRegistry.spacing.sm.dp))
                PrimaryButton(
                    label = chrome.saveLabel,
                    onClick = { if (saveEnabled) onSave() },
                    modifier =
                        Modifier
                            .fillMaxWidth()
                            .alpha(if (saveEnabled) 1f else DISABLED_ALPHA)
                            .semantics {
                                contentDescription = chrome.saveTag
                                if (!saveEnabled) disabled()
                            },
                )
                chrome.extraActions?.let { actions ->
                    Spacer(modifier = Modifier.height(ThemeRegistry.spacing.sm.dp))
                    actions()
                }
            }
        }
    }
}

private const val TITLE = "Connect to your Mac"
private const val INTRO = "Enter your Mac's address and the access key to finish setup."
private const val HOST_LABEL = "Mac address"
private const val HOST_PLACEHOLDER = "192.168.1.10:8642"
private const val TOKEN_LABEL = "Access key"
private const val VERIFY_LABEL = "Verify connection"
private const val SAVE_LABEL = "Save"
private const val DESC_SCREEN = "horizon_setup_screen"
private const val DESC_HOST = "horizon_setup_host_field"
private const val DESC_KEY_FIELD = "horizon_setup_token_field"
private const val DESC_VERIFY = "horizon_setup_verify_button"
private const val DESC_SAVE = "horizon_setup_save_button"
private const val DISABLED_ALPHA = 0.4f
