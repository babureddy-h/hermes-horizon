package com.horizon.feature.lock

import android.content.Context
import android.content.ContextWrapper
import android.os.Build
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricPrompt
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity

class BiometricAuth(
    private val activity: FragmentActivity,
    private val controller: AuthController,
) {
    private var activePrompt: BiometricPrompt? = null

    fun prompt() {
        val authenticators = allowedAuthenticators()
        val readiness = BiometricManager.from(activity).canAuthenticate(authenticators)
        if (readiness != BiometricManager.BIOMETRIC_SUCCESS) {
            controller.updateLockedStatus(AuthController.STATUS_UNAVAILABLE)
            return
        }

        val executor = ContextCompat.getMainExecutor(activity)
        val callback =
            object : BiometricPrompt.AuthenticationCallback() {
                override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                    activePrompt = null
                    controller.unlock()
                }

                override fun onAuthenticationFailed() {
                    controller.updateLockedStatus(AuthController.STATUS_RETRY_REQUIRED)
                }

                override fun onAuthenticationError(
                    errorCode: Int,
                    errString: CharSequence,
                ) {
                    activePrompt = null
                    if (controller.state.value == AuthState.LOCKED) {
                        controller.updateLockedStatus(AuthController.STATUS_RETRY_REQUIRED)
                    }
                }
            }

        val biometricPrompt = BiometricPrompt(activity, executor, callback)
        val promptInfo =
            BiometricPrompt.PromptInfo.Builder()
                .setTitle(PROMPT_TITLE)
                .setSubtitle(PROMPT_SUBTITLE)
                .setAllowedAuthenticators(authenticators)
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
                BiometricManager.Authenticators.BIOMETRIC_STRONG
            } else {
                BiometricManager.Authenticators.BIOMETRIC_WEAK
            }
        return biometricStrength or BiometricManager.Authenticators.DEVICE_CREDENTIAL
    }

    companion object {
        private const val PROMPT_TITLE = "Unlock Horizon"
        private const val PROMPT_SUBTITLE = "Confirm to continue"

        fun findFragmentActivity(context: Context): FragmentActivity? {
            var current: Context? = context
            while (current is ContextWrapper) {
                if (current is FragmentActivity) {
                    return current
                }
                current = current.baseContext
            }
            return null
        }
    }
}
