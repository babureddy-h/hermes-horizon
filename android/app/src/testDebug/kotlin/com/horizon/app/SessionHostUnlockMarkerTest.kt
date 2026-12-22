package com.horizon.app

import android.app.Application
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithContentDescription
import androidx.compose.ui.test.onNodeWithContentDescription
import com.horizon.core.network.ConnectionStatus
import com.horizon.core.network.ProbeOutcome
import com.horizon.core.session.CredentialVault
import com.horizon.core.session.SessionController
import com.horizon.core.session.StoredCredential
import com.horizon.feature.lock.AuthController
import com.horizon.feature.lock.AuthControllerOwner
import com.horizon.feature.lock.LockGate
import com.horizon.feature.lock.LockViewModel
import com.horizon.feature.onboarding.SetupOwner
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/**
 * Widget-level proof of the frozen unlocked-marker contract (defect D-002,
 * B002 acceptance remediation): `horizon_unlocked` must ride at the root of
 * the unlocked destination regardless of session/pairing state, and must
 * NEVER surface while the auth gate is locked (anti-leak).
 *
 * The seam test mirrors the production wiring shape end to end:
 * LockGate(AuthState.UNLOCKED) -> SessionHost -> setup home, driven through
 * the exact seam path (AuthController.applySeamResult).
 */
@RunWith(RobolectricTestRunner::class)
@Config(application = TestApplication::class, sdk = [34])
class SessionHostUnlockMarkerTest {
    @get:Rule
    val composeRule = createComposeRule()

    @Test
    fun unlockedUnpairedDestinationMarksHorizonUnlockedExactlyOnce() {
        val session = unpairedSession()
        val status = MutableStateFlow(ConnectionStatus.UNKNOWN)
        composeRule.setContent {
            SessionHost(session, status)
        }
        composeRule.onNodeWithContentDescription(DESC_SETUP).assertExists()
        composeRule.onNodeWithContentDescription(DESC_UNLOCKED).assertExists()
        assertEquals(1, composeRule.onAllNodesWithContentDescription(DESC_UNLOCKED).fetchSemanticsNodes().size)
    }

    @Test
    fun unlockedReEntryDestinationMarksHorizonUnlockedExactlyOnce() {
        val session = SessionController(FakeCredentialVault(null))
        session.onUnauthorized() // unconditional -> LOCKED_OUT, vault cleared
        val status = MutableStateFlow(ConnectionStatus.UNKNOWN)
        composeRule.setContent {
            SessionHost(session, status)
        }
        composeRule.onNodeWithContentDescription(DESC_REENTRY).assertExists()
        assertEquals(1, composeRule.onAllNodesWithContentDescription(DESC_UNLOCKED).fetchSemanticsNodes().size)
    }

    @Test
    fun seamSuccessOnUnpairedDeviceFlipsLockedGateOntoMarkedUnlockedDestination() {
        val auth = AuthController() // starts LOCKED
        val session = unpairedSession()
        val status = MutableStateFlow(ConnectionStatus.UNKNOWN)
        composeRule.setContent {
            LockGate(
                lockViewModel = LockViewModel(auth),
                unlockedContent = {
                    SessionHost(session, status)
                },
            )
        }
        // Anti-leak: while the gate is locked, only the lock marker exists.
        composeRule.onNodeWithContentDescription(DESC_LOCKED).assertExists()
        assertEquals(0, composeRule.onAllNodesWithContentDescription(DESC_UNLOCKED).fetchSemanticsNodes().size)

        // Exact production seam path: SEAM success flips the auth gate.
        auth.applySeamResult("success")

        // The unpaired destination now renders behind the gate, marked once.
        composeRule.waitUntil {
            composeRule.onAllNodesWithContentDescription(DESC_UNLOCKED).fetchSemanticsNodes().isNotEmpty()
        }
        composeRule.onNodeWithContentDescription(DESC_UNLOCKED).assertExists()
        composeRule.onNodeWithContentDescription(DESC_SETUP).assertExists()
        assertEquals(1, composeRule.onAllNodesWithContentDescription(DESC_UNLOCKED).fetchSemanticsNodes().size)
    }

    private fun unpairedSession(): SessionController =
        SessionController(FakeCredentialVault(null)).apply {
            runBlocking { restore() }
        }

    companion object {
        private const val DESC_LOCKED = "horizon_locked"
        private const val DESC_UNLOCKED = "horizon_unlocked"
        private const val DESC_SETUP = "horizon_setup_screen"
        private const val DESC_REENTRY = "horizon_reentry_screen"
    }
}

/**
 * Minimal owner bundle the feature ViewModels' default factories resolve from
 * the Application under test (mirrors HorizonApp's role, minus stores and IO).
 */
class TestApplication : Application(), AuthControllerOwner, SetupOwner {
    override val authController: AuthController = AuthController()
    override val sessionController: SessionController = SessionController(FakeCredentialVault(null))

    override suspend fun verifyConnection(
        host: String,
        token: String,
    ): ProbeOutcome = ProbeOutcome.Unreachable("test stub")
}

/** In-memory CredentialVault stand-in; no keystore, no Android runtime state. */
private class FakeCredentialVault(initial: StoredCredential?) : CredentialVault {
    private var credential = initial

    override fun load(): StoredCredential? = credential

    override fun save(newCredential: StoredCredential): Boolean {
        credential = newCredential
        return true
    }

    override fun clear() {
        credential = null
    }
}
