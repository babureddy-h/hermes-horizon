package com.horizon.feature.lock

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AuthUnlockTransitionTest {
    private val controller = AuthController()

    @Test
    fun freshControllerStartsLockedWithDefaultStatus() {
        assertEquals(AuthState.LOCKED, controller.state.value)
        assertEquals(AuthController.STATUS_LOCKED_DEFAULT, controller.status.value)
    }

    @Test
    fun unlockTransitionsFromDefaultState() {
        controller.unlock()

        assertEquals(AuthState.UNLOCKED, controller.state.value)
        assertEquals(AuthController.STATUS_UNLOCKED, controller.status.value)
    }

    @Test
    fun credentialSuccessUnlocksAfterUnavailableStatus() {
        controller.updateLockedStatus(AuthController.STATUS_UNAVAILABLE)
        assertEquals(AuthController.STATUS_UNAVAILABLE, controller.status.value)

        controller.unlock()

        assertEquals(AuthState.UNLOCKED, controller.state.value)
        assertEquals(AuthController.STATUS_UNLOCKED, controller.status.value)
    }

    @Test
    fun lateFailureCannotOverwriteUnlockedStatus() {
        controller.unlock()
        controller.updateLockedStatus(AuthController.STATUS_RETRY_REQUIRED)

        assertEquals(AuthState.UNLOCKED, controller.state.value)
        assertEquals(AuthController.STATUS_UNLOCKED, controller.status.value)
    }

    @Test
    fun lockRestoresDefaultStateAfterUnlock() {
        controller.unlock()
        controller.lock()

        assertEquals(AuthState.LOCKED, controller.state.value)
        assertEquals(AuthController.STATUS_LOCKED_DEFAULT, controller.status.value)
    }

    @Test
    fun unlockingTwiceIsIdempotent() {
        controller.unlock()
        controller.unlock()

        assertEquals(AuthState.UNLOCKED, controller.state.value)
        assertEquals(AuthController.STATUS_UNLOCKED, controller.status.value)
    }

    @Test
    fun seamResultsPreserveUnlockAndRetryTransitions() {
        controller.applySeamResult("success")
        assertEquals(AuthState.UNLOCKED, controller.state.value)
        assertEquals(AuthController.STATUS_UNLOCKED, controller.status.value)

        for (result in listOf("cancel", "deny")) {
            controller.lock()
            controller.applySeamResult(result)
            assertEquals(AuthState.LOCKED, controller.state.value)
            assertEquals(AuthController.STATUS_RETRY_REQUIRED, controller.status.value)
        }
    }

    @Test
    fun initialPromptCanOnlyBeConsumedOnce() {
        val viewModel = LockViewModel(controller)

        assertTrue(viewModel.consumeInitialPrompt())
        assertFalse(viewModel.consumeInitialPrompt())
    }
}
