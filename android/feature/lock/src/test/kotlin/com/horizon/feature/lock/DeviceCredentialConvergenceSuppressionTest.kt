package com.horizon.feature.lock

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class DeviceCredentialConvergenceSuppressionTest {
    private var keyguardLocked = true
    private val convergence = DeviceCredentialConvergence { keyguardLocked }

    @Test
    fun keyguardUnlockClearsThePreviousSuppression() {
        armWithSecureKeyguard()

        assertFalse(convergence.consume(appStillLocked = true))
        assertEquals(ConvergenceSuppression.KEYGUARD_STILL_LOCKED, convergence.lastSuppression)

        keyguardLocked = false
        assertTrue(convergence.consume(appStillLocked = true))
        assertEquals(ConvergenceSuppression.NONE, convergence.lastSuppression)
    }

    @Test
    fun neverArmedTrackerReportsNotArmed() {
        assertEquals(ConvergenceSuppression.NONE, convergence.lastSuppression)
        assertFalse(convergence.consume(appStillLocked = true))
        assertEquals(ConvergenceSuppression.NOT_ARMED, convergence.lastSuppression)
    }

    @Test
    fun answeredPromptReportsPromptInteracted() {
        armWithSecureKeyguard()
        convergence.notePromptAnswered()
        keyguardLocked = false

        assertFalse(convergence.consume(appStillLocked = true))
        assertEquals(ConvergenceSuppression.PROMPT_INTERACTED, convergence.lastSuppression)
    }

    @Test
    fun unlockedAppReportsAppNotLocked() {
        armWithSecureKeyguard()
        keyguardLocked = false

        assertFalse(convergence.consume(appStillLocked = false))
        assertEquals(ConvergenceSuppression.APP_NOT_LOCKED, convergence.lastSuppression)
    }

    @Test
    fun disarmedTrackerReportsNotArmed() {
        armWithSecureKeyguard()
        convergence.disarm()

        assertFalse(convergence.consume(appStillLocked = true))
        assertEquals(ConvergenceSuppression.NOT_ARMED, convergence.lastSuppression)
    }

    @Test
    fun staleKeyguardKeepsTheExistingSuppressionEvent() {
        val events = mutableListOf<String>()
        val tracker =
            DeviceCredentialConvergence(
                isKeyguardLocked = { true },
                nowMillis = { 1_000L },
                eventLog = { events += it },
            )
        tracker.armIfCredentialKeyguardAtStartup(keyguardLocked = true, keyguardSecure = true)

        assertFalse(tracker.consume(appStillLocked = true))
        assertEquals(
            "event=converge_suppressed reason=keyguard_still_locked armed=true prompt_interacted=false",
            events.last(),
        )
    }

    private fun armWithSecureKeyguard() {
        convergence.armIfCredentialKeyguardAtStartup(keyguardLocked = keyguardLocked, keyguardSecure = true)
    }
}
