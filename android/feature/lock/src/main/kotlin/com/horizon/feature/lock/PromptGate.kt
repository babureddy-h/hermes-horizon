package com.horizon.feature.lock

import androidx.biometric.BiometricPrompt

/**
 * Pure decision logic for defect D-001 round 2 (Batch B002 / Step 3.2:2):
 * the cold-start foreground race and the bounded transient-error retry policy.
 * Kept free of Android runtime state so it is unit-testable on the JVM.
 */
internal object PromptGate {
    /** Upper bound on automatic retries for transient (non-user-intent) auth errors. */
    const val MAX_TRANSIENT_RETRIES = 3

    private val BACKOFF_MS = longArrayOf(300L, 600L, 1_200L)

    enum class RetryDecision { RETRY, ACCEPT_USER_OUTCOME, GIVE_UP_UNAVAILABLE }

    /** The initial credential prompt may only fire when the host activity is RESUMED. */
    fun shouldStartInitialPrompt(hostResumed: Boolean): Boolean = hostResumed

    /** Explicit user-intent outcomes: never auto-retried (respect the cancel). */
    fun isExplicitUserIntent(errorCode: Int): Boolean =
        errorCode == BiometricPrompt.ERROR_USER_CANCELED ||
            errorCode == BiometricPrompt.ERROR_NEGATIVE_BUTTON

    /** Selects the outcome for an authentication error and the retry budget already used. */
    fun onTransientError(retriesUsed: Int, errorCode: Int): RetryDecision = when {
        isExplicitUserIntent(errorCode) -> RetryDecision.ACCEPT_USER_OUTCOME
        retriesUsed < MAX_TRANSIENT_RETRIES -> RetryDecision.RETRY
        else -> RetryDecision.GIVE_UP_UNAVAILABLE
    }

    /** Backoff for the upcoming retry attempt [retriesUsed] (0-based index into the table). */
    fun retryDelayMs(retriesUsed: Int): Long =
        BACKOFF_MS[retriesUsed.coerceIn(0, BACKOFF_MS.size - 1)]
}
