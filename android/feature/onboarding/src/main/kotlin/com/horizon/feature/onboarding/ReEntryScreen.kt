package com.horizon.feature.onboarding

import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.horizon.ui.PrimaryButton

/**
 * Lockout screen shown after the gateway answered HTTP 401 (S05 #13): host pre-filled,
 * token empty. Explains the refusal even when a Settings test triggers lockout (S07 #15).
 * "Re-enter credentials" saves and returns to PAIRED; "Clear credentials"
 * forgets everything and routes back to first-run setup.
 */
@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
fun ReEntryScreen(viewModel: ReEntryViewModel = viewModel(factory = ReEntryViewModel.Factory)) {
    LaunchedEffect(viewModel) { viewModel.prepareForReEntry() }
    val state by viewModel.state.collectAsStateWithLifecycle()
    SetupContent(
        state = state,
        onHostChange = viewModel::onHostChange,
        onTokenChange = viewModel::onTokenChange,
        onVerify = viewModel::verifyConnection,
        onSave = viewModel::save,
        chrome =
            SetupChrome(
                banner = LOCKOUT_BANNER,
                screenTag = DESC_REENTRY_SCREEN,
                saveLabel = REENTER_LABEL,
                saveTag = DESC_REENTRY_SAVE,
                extraActions = {
                    PrimaryButton(
                        label = CLEAR_LABEL,
                        onClick = viewModel::clearCredentials,
                        modifier =
                            Modifier
                                .fillMaxWidth()
                                .semantics { contentDescription = DESC_REENTRY_CLEAR },
                    )
                },
            ),
    )
}

internal const val LOCKOUT_BANNER =
    "Your access token was declined. Re-enter it to reconnect, or clear your credentials to start over."
private const val REENTER_LABEL = "Re-enter credentials"
private const val CLEAR_LABEL = "Clear credentials"
private const val DESC_REENTRY_SCREEN = "horizon_reentry_screen"
private const val DESC_REENTRY_SAVE = "horizon_reentry_save_button"
private const val DESC_REENTRY_CLEAR = "horizon_reentry_clear_button"
