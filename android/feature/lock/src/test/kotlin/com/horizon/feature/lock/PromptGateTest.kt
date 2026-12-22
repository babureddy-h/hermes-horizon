package com.horizon.feature.lock

import androidx.biometric.BiometricPrompt
import com.horizon.feature.lock.PromptGate.MAX_TRANSIENT_RETRIES
import com.horizon.feature.lock.PromptGate.RetryDecision
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PromptGateTest {
    @Test
    fun initialPromptRequiresResumedHost() {
        assertFalse(PromptGate.shouldStartInitialPrompt(hostResumed = false))
        assertTrue(PromptGate.shouldStartInitialPrompt(hostResumed = true))
    }

    @Test
    fun explicitUserOutcomesAreAcceptedEvenWithRetriesRemaining() {
        for (error in listOf(BiometricPrompt.ERROR_USER_CANCELED, BiometricPrompt.ERROR_NEGATIVE_BUTTON)) {
            assertTrue(PromptGate.isExplicitUserIntent(error))
            assertEquals(RetryDecision.ACCEPT_USER_OUTCOME, PromptGate.onTransientError(0, error))
        }
    }

    @Test
    fun transientAndUnknownErrorsRetryOnlyWithinBudget() {
        val errors =
            listOf(
                BiometricPrompt.ERROR_HW_UNAVAILABLE,
                BiometricPrompt.ERROR_HW_NOT_PRESENT,
                BiometricPrompt.ERROR_NO_BIOMETRICS,
                BiometricPrompt.ERROR_TIMEOUT,
                BiometricPrompt.ERROR_LOCKOUT,
                BiometricPrompt.ERROR_VENDOR,
                BiometricPrompt.ERROR_CANCELED,
                Int.MAX_VALUE,
            )
        for (error in errors) {
            assertFalse(PromptGate.isExplicitUserIntent(error))
            for (retriesUsed in 0 until MAX_TRANSIENT_RETRIES) {
                assertEquals(
                    "Error $error, retries used $retriesUsed",
                    RetryDecision.RETRY,
                    PromptGate.onTransientError(retriesUsed, error),
                )
            }
            for (retriesUsed in MAX_TRANSIENT_RETRIES..(MAX_TRANSIENT_RETRIES + 1)) {
                assertEquals(
                    "Error $error, retries used $retriesUsed",
                    RetryDecision.GIVE_UP_UNAVAILABLE,
                    PromptGate.onTransientError(retriesUsed, error),
                )
            }
        }
    }

    @Test
    fun retryDelayClampsOutsideTable() {
        assertEquals(300L, PromptGate.retryDelayMs(-1))
        assertEquals(1_200L, PromptGate.retryDelayMs(MAX_TRANSIENT_RETRIES))
        assertEquals(1_200L, PromptGate.retryDelayMs(Int.MAX_VALUE))
    }

    @Test
    fun exhaustedBudgetStopsLockoutAndTimeoutRetries() {
        for (error in listOf(BiometricPrompt.ERROR_LOCKOUT, BiometricPrompt.ERROR_TIMEOUT)) {
            assertEquals(
                RetryDecision.GIVE_UP_UNAVAILABLE,
                PromptGate.onTransientError(MAX_TRANSIENT_RETRIES, error),
            )
        }
    }

    @Test
    fun retryBudgetHasOneIncreasingDelayPerAttempt() {
        val delays = (0 until MAX_TRANSIENT_RETRIES).map(PromptGate::retryDelayMs)

        assertEquals(listOf(300L, 600L, 1_200L), delays)
    }
}
