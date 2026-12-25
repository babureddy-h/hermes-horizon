package com.horizon.feature.lock

import android.util.Log
import androidx.activity.compose.BackHandler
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
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.horizon.ui.CardSurface
import com.horizon.ui.PrimaryButton
import com.horizon.ui.ThemeRegistry

/** Sentinel meaning "no host-supplied content": the built-in [UnlockedHome] is shown. */
private val DefaultUnlockedContent: @Composable () -> Unit = {}

@Suppress("FunctionNaming", "ktlint:standard:function-naming", "LongMethod")
@Composable
fun LockGate(
    lockViewModel: LockViewModel = viewModel(factory = LockViewModel.Factory),
    promptRequest: Int = 0,
    unlockedContent: @Composable () -> Unit = DefaultUnlockedContent,
) {
    val authState by lockViewModel.authState.collectAsStateWithLifecycle()
    val statusText by lockViewModel.statusText.collectAsStateWithLifecycle()
    val context = LocalContext.current
    val activity = remember(context) { BiometricAuth.findFragmentActivity(context) }
    val biometricAuth =
        remember(activity, lockViewModel.authController) {
            activity?.let { BiometricAuth(it, lockViewModel.authController) }
        }
    val hostResumed = remember { mutableStateOf(false) }
    val handledRequest = remember { mutableStateOf(0) }

    DisposableEffect(activity) {
        val lifecycle = activity?.lifecycle
        val observer =
            LifecycleEventObserver { _, event ->
                when (event) {
                    Lifecycle.Event.ON_RESUME -> hostResumed.value = true
                    Lifecycle.Event.ON_PAUSE -> hostResumed.value = false
                    else -> Unit
                }
            }
        lifecycle?.addObserver(observer)
        // Composition can start after the host has already resumed.
        if (lifecycle?.currentState?.isAtLeast(Lifecycle.State.RESUMED) == true) {
            hostResumed.value = true
        }
        onDispose { lifecycle?.removeObserver(observer) }
    }

    BackHandler(enabled = authState == AuthState.LOCKED) {
        // Prevent bypassing or exiting the lock screen via system back while locked.
    }

    DisposableEffect(biometricAuth) {
        onDispose {
            biometricAuth?.cancel()
        }
    }

    LaunchedEffect(authState, hostResumed.value, promptRequest) {
        Log.d(LOG_TAG, "event=gate_eval auth_state=${authState.name} host_resumed=${hostResumed.value}")
        when {
            authState == AuthState.UNLOCKED -> {
                Log.d(LOG_TAG, "event=gate_branch branch=cancel_prompt reason=already_unlocked")
                handledRequest.value = promptRequest
                biometricAuth?.cancel()
            }
            !hostResumed.value -> {
                Log.d(LOG_TAG, "event=gate_branch branch=defer_prompt reason=host_not_resumed")
            }
            shouldPrompt(lockViewModel, hostResumed.value, promptRequest != handledRequest.value) -> {
                handledRequest.value = promptRequest
                Log.d(LOG_TAG, "event=gate_branch branch=start_initial_prompt")
                biometricAuth?.prompt()
            }
            else -> {
                Log.d(LOG_TAG, "event=gate_branch branch=flush_resume_retry")
                biometricAuth?.flushResumeRetry()
            }
        }
    }

    when (authState) {
        AuthState.LOCKED ->
            LockScreen(
                statusText = statusText,
                onRetry = { biometricAuth?.prompt() },
            )
        AuthState.UNLOCKED -> if (unlockedContent === DefaultUnlockedContent) UnlockedHome() else unlockedContent()
    }
}

private fun shouldPrompt(
    viewModel: LockViewModel,
    hostResumed: Boolean,
    requested: Boolean,
): Boolean {
    val initial = PromptGate.shouldStartInitialPrompt(hostResumed) && viewModel.consumeInitialPrompt()
    return requested || initial
}

@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
fun LockScreen(
    statusText: String,
    onRetry: () -> Unit,
) {
    Box(
        modifier =
            Modifier
                .fillMaxSize()
                .background(ThemeRegistry.colorScheme.background)
                .padding(ThemeRegistry.lockScreenPadding)
                .semantics { contentDescription = DESC_LOCKED },
        contentAlignment = Alignment.Center,
    ) {
        CardSurface(
            modifier =
                Modifier
                    .fillMaxWidth()
                    .widthIn(max = ThemeRegistry.maxCardWidth),
        ) {
            Column(
                modifier = Modifier.fillMaxWidth(),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center,
            ) {
                Text(
                    text = APP_HEADLINE,
                    style = ThemeRegistry.typography.headlineLarge,
                    color = ThemeRegistry.palette.ink,
                )
                Spacer(modifier = Modifier.height(ThemeRegistry.spacing.sm.dp))
                Text(
                    text = statusText,
                    style = ThemeRegistry.typography.bodyMedium,
                    color = ThemeRegistry.palette.inkMuted,
                )
                Spacer(modifier = Modifier.height(ThemeRegistry.spacing.xl.dp))
                PrimaryButton(
                    label = RETRY_BUTTON_LABEL,
                    onClick = onRetry,
                    modifier =
                        Modifier
                            .fillMaxWidth()
                            .semantics { contentDescription = DESC_RETRY },
                )
            }
        }
    }
}

@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
fun UnlockedHome() {
    LaunchedEffect(Unit) { Log.d(LOG_TAG, "event=horizon_unlocked_emitted") }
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
                    .widthIn(max = ThemeRegistry.maxCardWidth),
        ) {
            Column(
                modifier = Modifier.fillMaxWidth(),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center,
            ) {
                Text(
                    text = APP_HEADLINE,
                    style = ThemeRegistry.typography.headlineLarge,
                    color = ThemeRegistry.palette.ink,
                )
                Spacer(modifier = Modifier.height(ThemeRegistry.spacing.sm.dp))
                Text(
                    text = UNLOCKED_SUBTEXT,
                    style = ThemeRegistry.typography.bodyLarge,
                    color = ThemeRegistry.palette.inkMuted,
                )
            }
        }
    }
}

private const val APP_HEADLINE = "Horizon"
private const val UNLOCKED_SUBTEXT = "Vault arrives in Epic 1"
private const val RETRY_BUTTON_LABEL = "Unlock"
private const val DESC_LOCKED = "horizon_locked"
private const val DESC_UNLOCKED = "horizon_unlocked"
private const val LOG_TAG = "LockGate"
private const val DESC_RETRY = "horizon_auth_retry"
