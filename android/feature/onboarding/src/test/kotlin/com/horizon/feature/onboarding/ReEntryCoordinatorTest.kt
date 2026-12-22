package com.horizon.feature.onboarding

import com.horizon.core.network.ProbeOutcome
import com.horizon.core.session.CredentialVault
import com.horizon.core.session.SessionController
import com.horizon.core.session.SessionState
import com.horizon.core.session.StoredCredential
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

private const val FIXTURE_BEARER = "fixture-credential-reentry-0001"
private const val OLD_BEARER = "fixture-credential-old-0000001"

class ReEntryCoordinatorTest {
    private class FakeVault(
        var stored: StoredCredential? = null,
        var refuseSave: Boolean = false,
    ) : CredentialVault {
        override fun load(): StoredCredential? = stored

        override fun save(credential: StoredCredential): Boolean {
            if (refuseSave) return false
            stored = credential
            return true
        }

        override fun clear() {
            stored = null
        }
    }

    private fun lockedOut(vault: FakeVault = FakeVault()): Pair<SessionController, FakeVault> {
        val controller = SessionController(vault)
        controller.markPaired(StoredCredential("192.168.1.10", 8642, OLD_BEARER))
        controller.onUnauthorized()
        return controller to vault
    }

    private fun coordinator(controller: SessionController) = ReEntryCoordinator(controller, Dispatchers.Unconfined)

    @Test
    fun lockoutKeepsHostForPrefillAndNoBearer() {
        val (controller, vault) = lockedOut()
        assertEquals(SessionState.LOCKED_OUT, controller.state.value)
        assertEquals("192.168.1.10", coordinator(controller).prefilledHost())
        assertNull(controller.bearerOrNull())
        assertNull(vault.stored)
    }

    @Test
    fun reentryKeepsTheCustomizedPort() =
        runBlocking {
            val (controller, vault) = lockedOut()
            val coordinator = coordinator(controller)
            assertEquals(ReEntryCoordinator.SaveResult.Saved, coordinator.save("192.168.1.10:9443", FIXTURE_BEARER))
            controller.onUnauthorized()
            val prefilled = coordinator.prefilledHost()
            assertEquals("192.168.1.10:9443", prefilled)
            assertEquals(ReEntryCoordinator.SaveResult.Saved, coordinator.save(prefilled, FIXTURE_BEARER))
            assertEquals(9443, vault.stored?.port)
        }

    @Test
    fun saveAfterLockoutMarksPairedAndResumesBearer() =
        runBlocking {
            val (controller, vault) = lockedOut()
            val result = coordinator(controller).save("192.168.1.10", FIXTURE_BEARER)
            assertEquals(ReEntryCoordinator.SaveResult.Saved, result)
            assertEquals(SessionState.PAIRED, controller.state.value)
            assertEquals(FIXTURE_BEARER, controller.bearerOrNull())
            assertEquals(FIXTURE_BEARER, vault.stored?.bearer)
            assertFalse(result.toString().contains(FIXTURE_BEARER))
        }

    @Test
    fun invalidInputStoresNothingAndStaysLocked() =
        runBlocking {
            val (controller, _) = lockedOut()
            val result = coordinator(controller).save("192.168.1.10", "short")
            assertTrue(result is ReEntryCoordinator.SaveResult.Invalid)
            assertEquals(SessionState.LOCKED_OUT, controller.state.value)
            assertNull(controller.bearerOrNull())
        }

    @Test
    fun vaultRefusalKeepsLockout() =
        runBlocking {
            val (controller, vault) = lockedOut()
            vault.refuseSave = true
            val result = coordinator(controller).save("192.168.1.10", FIXTURE_BEARER)
            assertEquals(ReEntryCoordinator.SaveResult.StoreFailed, result)
            assertEquals(SessionState.LOCKED_OUT, controller.state.value)
            assertFalse(result.toString().contains(FIXTURE_BEARER))
        }

    @Test
    fun clearForgetsEverythingAndRoutesToSetup() =
        runBlocking {
            val (controller, vault) = lockedOut()
            coordinator(controller).clear()
            assertEquals(SessionState.UNPAIRED, controller.state.value)
            assertNull(controller.knownHostOrNull())
            assertNull(controller.bearerOrNull())
            assertNull(vault.stored)
        }

    @Test
    fun uiStateAndMessagesNeverContainTheToken() {
        val state = SetupUiState("192.168.1.10", FIXTURE_BEARER, statusText = SetupViewModel.STATUS_HALTED)
        assertFalse(state.toString().contains(FIXTURE_BEARER))
        val messages =
            listOf(
                ProbeOutcome.Connected,
                ProbeOutcome.Unauthorized,
                ProbeOutcome.UnexpectedStatus(403),
                ProbeOutcome.Unreachable("Network error"),
                ProbeOutcome.TrafficHalted,
            ).map { SetupViewModel.describe(it) } + LOCKOUT_BANNER + SetupViewModel.SAVE_FAILED
        messages.forEach { assertFalse(it.contains(FIXTURE_BEARER)) }
        assertEquals(
            "Session locked — re-enter your credentials.",
            SetupViewModel.describe(ProbeOutcome.TrafficHalted),
        )
    }
}
