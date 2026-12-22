package com.horizon.feature.lock

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class DeviceCredentialConvergenceLateRenderTest {
    private var keyguardLocked = true
    private var nowMillis = 1_000L
    private val convergence =
        DeviceCredentialConvergence(isKeyguardLocked = { keyguardLocked }, nowMillis = { nowMillis })

    @Test
    fun lateRenderStructuralFix() {
        armWithSecureKeyguard()
        keyguardLocked = false

        assertTrue(convergence.shouldConverge(appStillLocked = true))
    }

    @Test
    fun lateRenderConsumeSingleGrant() {
        armWithSecureKeyguard()
        keyguardLocked = false

        assertTrue(convergence.consume(appStillLocked = true))
        assertFalse(convergence.isArmed)
        assertFalse(convergence.consume(appStillLocked = true))
    }

    @Test
    fun renderedButUnansweredDoesNotBlock() {
        armWithSecureKeyguard()
        convergence.notePromptSessionStarted()
        keyguardLocked = false

        assertTrue(convergence.shouldConverge(appStillLocked = true))
    }

    @Test
    fun firstInteractionClosesWindowTerminally() {
        armWithSecureKeyguard()
        keyguardLocked = false
        convergence.notePromptAnswered()

        assertFalse(convergence.shouldConverge(appStillLocked = true))
        convergence.notePromptSessionStarted()
        assertFalse(convergence.shouldConverge(appStillLocked = true))
    }

    @Test
    fun windowExpiry() {
        armWithSecureKeyguard()
        keyguardLocked = false
        nowMillis += DeviceCredentialConvergence.CONVERGENCE_WINDOW_MILLIS

        assertTrue(convergence.shouldConverge(appStillLocked = true))
        nowMillis++
        assertFalse(convergence.shouldConverge(appStillLocked = true))
    }

    @Test
    fun lateConstructionDoesNotExtendStartupWindow() {
        val startupMillis = nowMillis
        nowMillis += DeviceCredentialConvergence.CONVERGENCE_WINDOW_MILLIS + 1
        keyguardLocked = false
        convergence.armIfCredentialKeyguardAtStartup(
            keyguardLocked = true,
            keyguardSecure = true,
            startupMillis = startupMillis,
        )

        assertFalse(convergence.shouldConverge(appStillLocked = true))
    }

    @Test
    fun appStillLockedPreconditionRetained() {
        armWithSecureKeyguard()
        keyguardLocked = false

        assertFalse(convergence.shouldConverge(appStillLocked = false))
    }

    @Test
    fun armPrerequisitesRetained() {
        keyguardLocked = false
        armWithSecureKeyguard()
        assertFalse(convergence.isArmed)

        keyguardLocked = true
        assertFalse(convergence.shouldConverge(appStillLocked = true))
        keyguardLocked = false
        assertFalse(convergence.shouldConverge(appStillLocked = true))

        convergence.armIfCredentialKeyguardAtStartup(keyguardLocked = true, keyguardSecure = false)
        assertFalse(convergence.isArmed)
        assertFalse(convergence.shouldConverge(appStillLocked = true))
    }

    private fun armWithSecureKeyguard() {
        convergence.armIfCredentialKeyguardAtStartup(keyguardLocked = keyguardLocked, keyguardSecure = true)
    }
}
