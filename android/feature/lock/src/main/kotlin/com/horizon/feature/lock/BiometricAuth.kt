package com.horizon.feature.lock

import android.app.KeyguardManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.Process
import android.os.SystemClock
import android.util.Log
import androidx.biometric.BiometricManager.Authenticators.BIOMETRIC_STRONG
import androidx.biometric.BiometricManager.Authenticators.BIOMETRIC_WEAK
import androidx.biometric.BiometricManager.Authenticators.DEVICE_CREDENTIAL
import androidx.biometric.BiometricPrompt
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity
import androidx.lifecycle.Lifecycle

/**
 * Decides the negative-button label for the unlock prompt.
 *
 * Invariant (androidx.biometric 1.1.0): PromptInfo.Builder.build() throws
 * IllegalArgumentException("Negative text must not be set if device credential
 * authentication is allowed.") when negative text is set while DEVICE_CREDENTIAL
 * is in the allowed-authenticator set. A negative-button label is therefore
 * NEVER paired with a set that includes DEVICE_CREDENTIAL. No UX is lost: the
 * platform credential prompt provides its own cancel/escape affordance.
 */
internal fun negativeButtonLabelFor(
    allowedAuthenticators: Int,
    candidateLabel: String?,
): String? =
    if (allowedAuthenticators and DEVICE_CREDENTIAL != 0) {
        null
    } else {
        candidateLabel
    }

/**
 * Thin wrapper over androidx.biometric's [BiometricPrompt] wired to the
 * [AuthController] state machine.
 *
 * Batch B002 / Step 3.2:2 root-cause fix (S02-T4): the gate must ALWAYS reach
 * the platform credential prompt when biometrics cannot carry authentication
 * (PIN-only devices, no enrollment, transient hardware/daemon states).
 * [BiometricManager.canAuthenticate] is advisory only — gating on it
 * dead-ended the gate with STATUS_UNAVAILABLE and never engaged
 * BiometricPrompt's credential path. That dead end is the app-side root cause
 * of the S02-T4 residual flakiness (~50% failure on PIN-prompt/unlock on
 * PIN-only devices). With DEVICE_CREDENTIAL in the allowed-authenticator set
 * the platform performs the credential fallback itself, so [prompt] proceeds
 * straight to authenticate() and lets the platform pick the biometric or
 * credential UI. androidx.biometric 1.1.0 FORBIDS pairing a negative-button
 * label with DEVICE_CREDENTIAL (see [negativeButtonLabelFor], defect D-001,
 * Batch B002 / Step 3.2:2), so no negative-button label is set in that case.
 * The frozen S02-T1 encoding documents exactly this behaviour: with no
 * fingerprint enrolled the platform shows the DEVICE_CREDENTIAL fallback of
 * the same BiometricPrompt.
 *
 * D-001 r4 arms from the process-start keyguard snapshot even when Compose constructs this
 * wrapper after keyguard dismissal. Convergence can happen before the prompt renders or
 * receives a callback. The first callback hands ownership to the prompt. The 30-second
 * eligibility window and single grant are shared across wrappers in the cold-start process.
 * D-001 r5c bounds delayed convergence rechecks after stale keyguard reads.
 */
@Suppress("TooManyFunctions")
class BiometricAuth(
    private val activity: FragmentActivity,
    private val controller: AuthController,
) {
    private var activePrompt: BiometricPrompt? = null
    private val retryHandler = Handler(Looper.getMainLooper())
    private var pendingRetry: Runnable? = null
    private var transientRetriesUsed = 0
    private var keyguardStaleRechecksUsed = 0
    private var pendingKeyguardRecheck: Runnable? = null
    private val convergence: DeviceCredentialConvergence
    private var convergenceReceiverRegistered = false
    private val convergenceReceiver =
        object : BroadcastReceiver() {
            override fun onReceive(
                context: Context,
                intent: Intent,
            ) {
                Log.d(LOG_TAG, "event=receiver_received action=${intent.action}")
                tryConvergeFromDeviceUnlock("user_present_broadcast")
            }
        }

    init {
        convergence = processConvergence(activity.applicationContext)
        if (convergence.isArmed) {
            // Application registration avoids activity-scoped delivery state. Convergence and cancel unregister it.
            ContextCompat.registerReceiver(
                activity.applicationContext,
                convergenceReceiver,
                IntentFilter(Intent.ACTION_USER_PRESENT),
                ContextCompat.RECEIVER_NOT_EXPORTED,
            )
            convergenceReceiverRegistered = true
            Log.d(LOG_TAG, "event=receiver_register registered=true armed=true")
        } else {
            Log.d(LOG_TAG, "event=receiver_register registered=false")
        }
    }

    /** Starts a fresh prompt with the full automatic retry budget. */
    fun prompt() {
        Log.d(LOG_TAG, "event=prompt_request")
        clearPendingRetry()
        transientRetriesUsed = 0
        convergence.notePromptSessionStarted()
        if (!tryConvergeFromDeviceUnlock("prompt_request")) attemptPrompt()
    }

    private fun attemptPrompt() {
        val executor = ContextCompat.getMainExecutor(activity)
        val callback =
            object : BiometricPrompt.AuthenticationCallback() {
                /**
                 * Single convergence point for every credential success, including SystemUI
                 * device-credential fallback (D-001 round 2, guarantee #3).
                 */
                override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                    Log.d(LOG_TAG, "event=prompt_callback callback=succeeded")
                    convergence.notePromptAnswered()
                    activePrompt = null
                    controller.unlock()
                }

                override fun onAuthenticationFailed() {
                    Log.d(LOG_TAG, "event=prompt_callback callback=failed error_code=none")
                    convergence.notePromptAnswered()
                    activePrompt = null
                    controller.updateLockedStatus(AuthController.STATUS_RETRY_REQUIRED)
                }

                override fun onAuthenticationError(
                    errorCode: Int,
                    errString: CharSequence,
                ) {
                    convergence.notePromptAnswered()
                    activePrompt = null
                    val outcome = PromptGate.onTransientError(transientRetriesUsed, errorCode)
                    Log.d(LOG_TAG, "event=prompt_callback callback=error error_code=$errorCode outcome=${outcome.name}")
                    when (outcome) {
                        PromptGate.RetryDecision.RETRY -> scheduleTransientRetry()
                        PromptGate.RetryDecision.ACCEPT_USER_OUTCOME -> {
                            Log.d(LOG_TAG, "event=retry_gave_up outcome=user_outcome")
                            controller.updateLockedStatus(AuthController.STATUS_RETRY_REQUIRED)
                        }
                        PromptGate.RetryDecision.GIVE_UP_UNAVAILABLE -> {
                            Log.d(LOG_TAG, "event=retry_gave_up outcome=unavailable")
                            controller.updateLockedStatus(AuthController.STATUS_UNAVAILABLE)
                        }
                    }
                }
            }
        val biometricPrompt = BiometricPrompt(activity, executor, callback)
        val allowed = allowedAuthenticators()
        val builder =
            BiometricPrompt.PromptInfo.Builder()
                .setTitle(PROMPT_TITLE)
                .setSubtitle(PROMPT_SUBTITLE)
                .setAllowedAuthenticators(allowed)
        // androidx.biometric 1.1.0 throws IllegalArgumentException if negative text is set
        // while DEVICE_CREDENTIAL is allowed (D-001, Step 3.2:2 / Batch B002); the label is
        // applied only when negativeButtonLabelFor() permits it.
        negativeButtonLabelFor(allowed, CREDENTIAL_BUTTON_LABEL)?.let { builder.setNegativeButtonText(it) }
        val promptInfo = builder.build()
        activePrompt = biometricPrompt
        biometricPrompt.authenticate(promptInfo)
    }

    private fun clearPendingRetry() {
        pendingRetry?.let { retryHandler.removeCallbacks(it) }
        pendingRetry = null
        clearPendingKeyguardRecheck()
    }

    private fun scheduleTransientRetry() {
        if (controller.state.value != AuthState.LOCKED) {
            Log.d(LOG_TAG, "event=transient_retry_dropped reason=unlocked")
            return
        }
        val delayMs = PromptGate.retryDelayMs(transientRetriesUsed)
        transientRetriesUsed += 1
        val runnable =
            Runnable {
                if (controller.state.value != AuthState.LOCKED) {
                    pendingRetry = null
                    Log.d(LOG_TAG, "event=transient_retry_dropped reason=unlocked")
                    return@Runnable
                }
                if (activityIsResumed()) {
                    pendingRetry = null
                    if (!tryConvergeFromDeviceUnlock("transient_retry")) attemptPrompt()
                } else {
                    Log.d(LOG_TAG, "event=transient_retry_dropped reason=host_not_resumed")
                }
                // Keep the retry pending for flushResumeRetry() if the host is paused.
            }
        clearPendingRetry()
        pendingRetry = runnable
        retryHandler.postDelayed(runnable, delayMs)
        Log.d(
            LOG_TAG,
            "event=transient_retry_scheduled retries_used=$transientRetriesUsed delay_ms=$delayMs" +
                " reason=transient_error",
        )
    }

    /** Runs a pending retry when the locked host returns to RESUMED. */
    fun flushResumeRetry() {
        val runnable = pendingRetry
        if (runnable == null) {
            Log.d(LOG_TAG, "event=resume_retry_flush fired=false")
            return
        }
        if (controller.state.value == AuthState.LOCKED && activityIsResumed()) {
            clearPendingRetry()
            if (!tryConvergeFromDeviceUnlock("resume_flush")) attemptPrompt()
            Log.d(LOG_TAG, "event=resume_retry_flush fired=true")
        } else {
            Log.d(LOG_TAG, "event=resume_retry_flush fired=false")
        }
    }

    private fun tryConvergeFromDeviceUnlock(trigger: String): Boolean {
        Log.d(LOG_TAG, "event=converge_attempt trigger=$trigger armed=${convergence.isArmed}")
        if (!convergence.isArmed || !convergence.consume(controller.state.value == AuthState.LOCKED)) {
            if (convergence.isArmed) scheduleKeyguardStaleRecheck() else clearPendingKeyguardRecheck()
            return false
        }
        convergeFromDeviceCredential(trigger)
        return true
    }

    /** Schedules a bounded recheck after a stale keyguard read. Each recheck runs the full convergence gate. */
    private fun scheduleKeyguardStaleRecheck() {
        if (pendingKeyguardRecheck != null ||
            convergence.lastSuppression != ConvergenceSuppression.KEYGUARD_STILL_LOCKED
        ) {
            return
        }
        val intervalMs = KeyguardStaleRecheckPolicy.recheckIntervalMs(keyguardStaleRechecksUsed)
        if (intervalMs == null) {
            Log.d(LOG_TAG, "event=convergence_recheck_exhausted used=$keyguardStaleRechecksUsed")
            return
        }
        keyguardStaleRechecksUsed += 1
        val attempt = keyguardStaleRechecksUsed
        Log.d(LOG_TAG, "event=convergence_recheck_scheduled attempt=$attempt delay_millis=$intervalMs")
        val runnable =
            Runnable {
                pendingKeyguardRecheck = null
                if (controller.state.value != AuthState.LOCKED) {
                    Log.d(LOG_TAG, "event=convergence_recheck_dropped reason=host_not_locked")
                    return@Runnable
                }
                tryConvergeFromDeviceUnlock("keyguard_stale_recheck#$attempt")
            }
        pendingKeyguardRecheck = runnable
        retryHandler.postDelayed(runnable, intervalMs)
    }

    private fun clearPendingKeyguardRecheck() {
        pendingKeyguardRecheck?.let { retryHandler.removeCallbacks(it) }
        pendingKeyguardRecheck = null
        keyguardStaleRechecksUsed = 0
    }

    private fun convergeFromDeviceCredential(trigger: String) {
        unregisterConvergenceReceiverQuietly()
        clearPendingRetry()
        activePrompt?.cancelAuthentication()
        activePrompt = null
        Log.d(LOG_TAG, "event=unlock_transition source=device_credential_convergence trigger=$trigger")
        controller.unlock()
    }

    private fun unregisterConvergenceReceiverQuietly() {
        if (!convergenceReceiverRegistered) return
        convergenceReceiverRegistered = false
        try {
            activity.applicationContext.unregisterReceiver(convergenceReceiver)
            Log.d(LOG_TAG, "event=receiver_unregister result=ok")
        } catch (error: IllegalArgumentException) {
            Log.d(LOG_TAG, "event=receiver_unregister result=error error_class=${error.javaClass.simpleName}")
        }
    }

    private fun activityIsResumed(): Boolean = activity.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)

    fun cancel() {
        unregisterConvergenceReceiverQuietly()
        clearPendingRetry()
        activePrompt?.cancelAuthentication()
        activePrompt = null
    }

    private fun allowedAuthenticators(): Int {
        val biometricStrength =
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                BIOMETRIC_STRONG
            } else {
                @Suppress("DEPRECATION")
                BIOMETRIC_WEAK
            }
        return biometricStrength or DEVICE_CREDENTIAL
    }

    companion object {
        private const val LOG_TAG = "BiometricAuth"
        private const val PROMPT_TITLE = "Unlock Horizon"
        private const val PROMPT_SUBTITLE = "Confirm to continue"
        private const val CREDENTIAL_BUTTON_LABEL = "Use device credential"

        // LockGate and the Android callbacks use the tracker on the main thread.
        private var startupConvergence: DeviceCredentialConvergence? = null

        private fun processConvergence(context: Context): DeviceCredentialConvergence {
            startupConvergence?.let { return it }
            val keyguard = ContextCompat.getSystemService(context, KeyguardManager::class.java)
            val convergence =
                DeviceCredentialConvergence(
                    isKeyguardLocked = { keyguard?.isKeyguardLocked != false },
                    nowMillis = SystemClock::elapsedRealtime,
                    eventLog = { message -> Log.d(DeviceCredentialConvergence.LOG_TAG, message) },
                )
            val snapshot = ColdStartKeyguardSnapshot
            Log.d(
                LOG_TAG,
                "event=snapshot_read has_record=${snapshot.hasRecord}" +
                    " process_start_elapsed_realtime=${Process.getStartElapsedRealtime()}",
            )
            if (snapshot.hasRecord) {
                convergence.armIfCredentialKeyguardAtStartup(
                    keyguardLocked = snapshot.lockedAtProcessStart == true,
                    keyguardSecure = snapshot.secureAtProcessStart == true,
                    startupMillis = Process.getStartElapsedRealtime(),
                )
            } else {
                convergence.armIfCredentialKeyguardAtStartup(
                    keyguardLocked = keyguard?.isKeyguardLocked == true,
                    keyguardSecure = keyguard?.isKeyguardSecure == true,
                )
            }
            startupConvergence = convergence
            return convergence
        }

        fun findFragmentActivity(context: android.content.Context): FragmentActivity? {
            var candidate = context
            while (candidate is android.content.ContextWrapper) {
                if (candidate is FragmentActivity) return candidate
                candidate = candidate.baseContext
            }
            return null
        }
    }
}
