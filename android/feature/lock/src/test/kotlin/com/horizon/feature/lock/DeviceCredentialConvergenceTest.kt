package com.horizon.feature.lock

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class DeviceCredentialConvergenceTest {
    private var keyguardLocked = true
    private val convergence = DeviceCredentialConvergence { keyguardLocked }

    @Test
    fun startupDeviceUnlockSatisfiesPendingAppPrompt() {
        armWithSecureKeyguard()
        keyguardLocked = false
        convergence.notePromptSessionStarted()

        assertTrue(convergence.shouldConverge(appStillLocked = true))
    }

    @Test
    fun lockedKeyguardKeepsAppPromptPending() {
        armWithSecureKeyguard()
        convergence.notePromptSessionStarted()

        assertFalse(convergence.shouldConverge(appStillLocked = true))
    }

    @Test
    fun answeredAppPromptPreventsConvergence() {
        armWithSecureKeyguard()
        convergence.notePromptSessionStarted()
        convergence.notePromptAnswered()
        keyguardLocked = false

        assertFalse(convergence.shouldConverge(appStillLocked = true))
    }

    @Test
    fun unlockedKeyguardAtStartupNeverArmsConvergence() {
        keyguardLocked = false
        armWithSecureKeyguard()

        assertFalse(convergence.isArmed)
        assertFalse(convergence.shouldConverge(appStillLocked = true))

        keyguardLocked = true
        assertFalse(convergence.shouldConverge(appStillLocked = true))
        keyguardLocked = false
        assertFalse(convergence.shouldConverge(appStillLocked = true))
    }

    @Test
    fun swipeOnlyKeyguardAtStartupNeverArmsConvergence() {
        convergence.armIfCredentialKeyguardAtStartup(keyguardLocked = true, keyguardSecure = false)
        keyguardLocked = false

        assertFalse(convergence.isArmed)
        assertFalse(convergence.shouldConverge(appStillLocked = true))
    }

    @Test
    fun alreadyUnlockedAppDoesNotConverge() {
        armWithSecureKeyguard()
        convergence.notePromptSessionStarted()
        keyguardLocked = false

        assertFalse(convergence.shouldConverge(appStillLocked = false))
    }

    @Test
    fun deferredRetryCanConvergeUntilPromptCallbackArrives() {
        armWithSecureKeyguard()
        convergence.notePromptSessionStarted()
        assertFalse(convergence.shouldConverge(appStillLocked = true))

        keyguardLocked = false
        assertTrue(convergence.shouldConverge(appStillLocked = true))

        convergence.notePromptAnswered()
        assertFalse(convergence.shouldConverge(appStillLocked = true))
    }

    @Test
    fun deviceUnlockCanBeConsumedOnlyOnce() {
        armWithSecureKeyguard()
        keyguardLocked = false

        assertTrue(convergence.consume(appStillLocked = true))
        assertFalse(convergence.isArmed)
        assertFalse(convergence.consume(appStillLocked = true))
    }

    @Test
    fun disarmPreventsConvergence() {
        armWithSecureKeyguard()
        keyguardLocked = false
        convergence.disarm()

        assertFalse(convergence.isArmed)
        assertFalse(convergence.shouldConverge(appStillLocked = true))
    }

    @Test
    fun consumeWhileAppIsUnlockedPreservesEligibility() {
        armWithSecureKeyguard()
        keyguardLocked = false

        assertFalse(convergence.consume(appStillLocked = false))
        assertTrue(convergence.isArmed)
        assertTrue(convergence.consume(appStillLocked = true))
    }

    private fun armWithSecureKeyguard() {
        convergence.armIfCredentialKeyguardAtStartup(keyguardLocked = keyguardLocked, keyguardSecure = true)
    }
}
