package com.horizon.core.storage

import com.horizon.core.session.SessionController
import com.horizon.core.session.SessionState
import com.horizon.core.session.StoredCredential
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.io.File
import java.nio.file.Files

/**
 * Contract coverage for the credential lifecycle (S03 #11 / S05 #13, R-001 + R-003)
 * driven through real production wiring: real [SessionController] over a real
 * [CredentialStore] and a real file on disk. Only the platform keystore primitive
 * ([SecretCipher]) is a test double, because AndroidKeyStore does not exist on the
 * JVM; sealing layout, atomic save, blob handling and every state transition below
 * are the shipping implementations.
 */
private class ReversalCipher : SecretCipher {
    override fun encrypt(plaintext: ByteArray): ByteArray = PREFIX + plaintext.reversedArray()

    override fun decrypt(ciphertext: ByteArray): ByteArray {
        require(ciphertext.size >= PREFIX.size && ciphertext.copyOf(PREFIX.size).contentEquals(PREFIX)) { "bad blob" }
        return ciphertext.copyOfRange(PREFIX.size, ciphertext.size).reversedArray()
    }

    private companion object {
        val PREFIX = "CONTRACT-SEAL:".toByteArray()
    }
}

class LockoutLifecycleContractTest {
    private lateinit var dir: File
    private val cipher = ReversalCipher()
    private val credential = StoredCredential("192.168.1.10", 8642, "lifecycle-bearer-value-77")

    @Before
    fun setUp() {
        dir = Files.createTempDirectory("vault-contract-test").toFile()
    }

    @After
    fun tearDown() {
        dir.deleteRecursively()
    }

    private fun blobFile() = File(dir, CredentialStore.BLOB_NAME)

    private fun store() = CredentialStore(cipher, dir)

    private fun restartedController(): SessionController = SessionController(store()).also { it.restore() }

    @Test
    fun s03R001ColdStartRestoresPairedFromTheRealBlob() {
        val controller = SessionController(store())
        controller.restore()
        assertEquals(SessionState.UNPAIRED, controller.state.value)

        assertTrue(controller.markPaired(credential))
        assertEquals(SessionState.PAIRED, controller.state.value)
        assertTrue(blobFile().isFile)

        // Simulated process restart: fresh controller over the same on-disk vault.
        val restarted = restartedController()
        assertEquals(SessionState.PAIRED, restarted.state.value)
        assertEquals(credential.bearer, restarted.bearerOrNull())
        assertEquals(credential.host, restarted.knownHostOrNull())
        assertEquals(credential.port, restarted.knownPort())
    }

    @Test
    fun s03R003LockoutClearsTheVaultSoRestartLandsUnpaired() {
        val controller = SessionController(store())
        controller.restore()
        controller.markPaired(credential)

        controller.onUnauthorized()
        assertEquals(SessionState.LOCKED_OUT, controller.state.value)
        assertNull(controller.bearerOrNull())
        // In-session the host/port survive so re-entry only asks for the credential…
        assertEquals(credential.host, controller.knownHostOrNull())
        assertEquals(credential.port, controller.knownPort())
        // …but the stored credential is gone, so a restart cannot resurrect it.
        assertFalse(blobFile().exists())

        val restarted = restartedController()
        assertEquals(SessionState.UNPAIRED, restarted.state.value)
        assertNull(restarted.bearerOrNull())
        assertNull(restarted.knownHostOrNull())
        assertNull(restarted.knownPort())
    }

    @Test
    fun s03R003ForgetAfterLockoutReturnsToFirstRunSetup() {
        val controller = SessionController(store())
        controller.restore()
        controller.markPaired(credential)
        controller.onUnauthorized()

        controller.forget()
        assertEquals(SessionState.UNPAIRED, controller.state.value)
        assertNull(controller.bearerOrNull())
        assertNull(controller.knownHostOrNull())
        assertNull(controller.knownPort())
        assertFalse(blobFile().exists())
        assertNull(store().load())
    }

    @Test
    fun s03R001UnreadableBlobAtColdStartDropsToUnpairedAndIsReplaceable() {
        blobFile().writeBytes(byteArrayOf(9, 8, 7, 6))

        val controller = SessionController(store())
        controller.restore()
        assertEquals(SessionState.UNPAIRED, controller.state.value)
        assertNull(controller.bearerOrNull())

        // A dead blob cannot wedge setup: a fresh save replaces it outright.
        assertTrue(controller.markPaired(credential))
        val restarted = restartedController()
        assertEquals(SessionState.PAIRED, restarted.state.value)
        assertEquals(credential.bearer, restarted.bearerOrNull())
    }
}
