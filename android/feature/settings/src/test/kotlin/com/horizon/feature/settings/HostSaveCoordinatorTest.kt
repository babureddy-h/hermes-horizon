package com.horizon.feature.settings

import com.horizon.core.session.CredentialVault
import com.horizon.core.session.SessionController
import com.horizon.core.session.StoredCredential
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class HostSaveCoordinatorTest {
    private enum class SaveBehavior { OK, RETURN_FALSE, THROW, CORRUPT_READBACK }

    private class FakeVault(
        var stored: StoredCredential? = null,
        var saveBehavior: SaveBehavior = SaveBehavior.OK,
        var failRestore: Boolean = false,
    ) : CredentialVault {
        private var corrupted = false

        override fun load(): StoredCredential? = stored

        override fun save(credential: StoredCredential): Boolean {
            if (corrupted && failRestore) return false
            return when (saveBehavior) {
                SaveBehavior.OK -> {
                    stored = credential
                    true
                }
                SaveBehavior.RETURN_FALSE -> false
                SaveBehavior.THROW -> error("boom")
                SaveBehavior.CORRUPT_READBACK -> {
                    if (corrupted) {
                        stored = credential
                    } else {
                        corrupted = true
                        stored = credential.copy(host = "tampered.example")
                    }
                    true
                }
            }
        }

        override fun clear() {
            stored = null
        }
    }

    private val original = StoredCredential(OLD_HOST, OLD_PORT, BEARER)
    private lateinit var vault: FakeVault
    private lateinit var controller: SessionController
    private lateinit var coordinator: HostSaveCoordinator

    @Before
    fun setUp() {
        vault = FakeVault(stored = original)
        controller = SessionController(vault)
        controller.restore()
        coordinator = HostSaveCoordinator(controller, vault)
    }

    private fun assertOriginalIntact() {
        assertEquals(OLD_HOST, controller.knownHostOrNull())
        assertEquals(OLD_PORT, controller.knownPort())
        assertEquals(original, vault.load())
    }

    @Test
    fun successfulSaveUpdatesMemoryAndStorageAndKeepsBearer() =
        runBlocking {
            val result = coordinator.saveHost(NEW_HOST, NEW_PORT)
            assertEquals(HostSaveCoordinator.Result.Saved, result)
            assertEquals(NEW_HOST, controller.knownHostOrNull())
            val stored = vault.load()
            assertNotNull(stored)
            assertEquals(NEW_HOST, stored!!.host)
            assertEquals(NEW_PORT, stored.port)
            assertTrue(stored.bearer == BEARER)
            assertTrue(controller.bearerOrNull() == BEARER)
        }

    @Test
    fun refusedWriteIsSaveFailedAndPreviousIntact() =
        runBlocking {
            vault.saveBehavior = SaveBehavior.RETURN_FALSE
            assertEquals(HostSaveCoordinator.Result.SaveFailed, coordinator.saveHost(NEW_HOST, NEW_PORT))
            assertOriginalIntact()
        }

    @Test
    fun throwingWriteIsSaveFailedAndPreviousIntact() =
        runBlocking {
            vault.saveBehavior = SaveBehavior.THROW
            assertEquals(HostSaveCoordinator.Result.SaveFailed, coordinator.saveHost(NEW_HOST, NEW_PORT))
            assertOriginalIntact()
        }

    @Test
    fun readBackMismatchRollsBackMemoryAndStorage() =
        runBlocking {
            vault.saveBehavior = SaveBehavior.CORRUPT_READBACK
            assertEquals(HostSaveCoordinator.Result.RolledBack, coordinator.saveHost(NEW_HOST, NEW_PORT))
            assertEquals(OLD_HOST, controller.knownHostOrNull())
            assertEquals(OLD_HOST, vault.load()!!.host)
            assertEquals(OLD_PORT, vault.load()!!.port)
        }

    @Test
    fun readBackMismatchWithFailedRestoreIsRestoreFailed() =
        runBlocking {
            vault.saveBehavior = SaveBehavior.CORRUPT_READBACK
            vault.failRestore = true
            assertEquals(HostSaveCoordinator.Result.RestoreFailed, coordinator.saveHost(NEW_HOST, NEW_PORT))
        }

    @Test
    fun emptyVaultIsNoStoredCredential() =
        runBlocking {
            val empty = FakeVault()
            val result = HostSaveCoordinator(SessionController(empty), empty).saveHost(NEW_HOST, NEW_PORT)
            assertEquals(HostSaveCoordinator.Result.NoStoredCredential, result)
        }

    private companion object {
        const val OLD_HOST = "192.168.1.10"
        const val OLD_PORT = 8642
        const val NEW_HOST = "mac.local"
        const val NEW_PORT = 9000
        const val BEARER = "test-bearer-placeholder"
    }
}
