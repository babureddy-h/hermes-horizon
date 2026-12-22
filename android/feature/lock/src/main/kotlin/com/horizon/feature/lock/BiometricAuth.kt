package com.horizon.feature.lock

import android.os.Build
import androidx.biometric.BiometricManager.Authenticators.BIOMETRIC_STRONG
import androidx.biometric.BiometricManager.Authenticators.BIOMETRIC_WEAK
import androidx.biometric.BiometricManager.Authenticators.DEVICE_CREDENTIAL
import androidx.biometric.BiometricPrompt
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity

/**
 * Thin wrapper over androidx.biometric's [BiometricPrompt] wired to the
 * [AuthController] state machine.
 *
 * Batch B002 / Step 3.4:2 root-cause fix (S02-T4): the gate must ALWAYS reach
 * the platform credential prompt when biometrics cannot carry authentication
 * (PIN-only devices, no enrollment, transient hardware/daemon states).
 * [BiometricManager.canAuthenticate] is advisory only — gating on it
 * dead-ended the gate with STATUS_UNAVAILABLE and never engaged
 * BiometricPrompt's credential path. That dead end is the app-side root cause
 * of the S02-T4 residual flakiness (~50% failure on PIN-prompt/unlock on
 * PIN-only devices). BiometricPrompt performs the DEVICE_CREDENTIAL fallback
 * itself when the allowed-authenticator set includes DEVICE_CREDENTIAL and a
 * negative-button label is supplied, so [prompt] now proceeds straight to
 * authenticate() and lets the platform pick the biometric or credential UI.
 * The frozen S02-T1 encoding documents exactly this behaviour: with no
 * fingerprint enrolled the platform shows the DEVICE_CREDENTIAL fallback of
 * the same BiometricPrompt.
 */
class BiometricAuth(
    private val activity: FragmentActivity,
    private val controller: AuthController,
) {
    private var activePrompt: BiometricPrompt? = null

    fun prompt() {
        val executor = ContextCompat.getMainExecutor(activity)
        val callback =
            object : BiometricPrompt.AuthenticationCallback() {
                override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                    activePrompt = null
                    controller.unlock()
                }

                override fun onAuthenticationFailed() {
                    activePrompt = null
                    controller.updateLockedStatus(AuthController.STATUS_RETRY_REQUIRED)
                }

                override fun onAuthenticationError(
                    errorCode: Int,
                    errString: CharSequence,
                ) {
                    activePrompt = null
                    when (errorCode) {
                        BiometricPrompt.ERROR_USER_CANCELED,
                        BiometricPrompt.ERROR_NEGATIVE_BUTTON,
                        BiometricPrompt.ERROR_CANCELED,
                        BiometricPrompt.ERROR_TIMEOUT,
                        BiometricPrompt.ERROR_LOCKOUT,
                        ->
                            controller.updateLockedStatus(AuthController.STATUS_RETRY_REQUIRED)
                        else ->
                            controller.updateLockedStatus(AuthController.STATUS_UNAVAILABLE)
                    }
                }
            }
        val biometricPrompt = BiometricPrompt(activity, executor, callback)
        val promptInfo =
            BiometricPrompt.PromptInfo.Builder()
                .setTitle(PROMPT_TITLE)
                .setSubtitle(PROMPT_SUBTITLE)
                // Required whenever DEVICE_CREDENTIAL is in the allowed set: supplies the
                // negative-button path AND enables the platform's automatic credential
                // fallback UI (the S02-T4 device-credential prompt on PIN-only devices).
                .setNegativeButtonText(CREDENTIAL_BUTTON_LABEL)
                .setAllowedAuthenticators(allowedAuthenticators())
                .build()
        activePrompt = biometricPrompt
        biometricPrompt.authenticate(promptInfo)
    }

    fun cancel() {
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
        private const val PROMPT_TITLE = "Unlock Horizon"
        private const val PROMPT_SUBTITLE = "Confirm to continue"
        private const val CREDENTIAL_BUTTON_LABEL = "Use device credential"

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
