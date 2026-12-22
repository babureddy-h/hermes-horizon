package com.horizon.core.storage

import com.horizon.core.session.StoredCredential
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.io.File
import java.nio.file.Files

private class PrefixCipher : SecretCipher {
    var failEncrypt = false

    override fun encrypt(plaintext: ByteArray): ByteArray {
        check(!failEncrypt) { "encrypt failed" }
        return PREFIX + plaintext.reversedArray()
    }

    override fun decrypt(ciphertext: ByteArray): ByteArray {
        require(ciphertext.size >= PREFIX.size && ciphertext.copyOf(PREFIX.size).contentEquals(PREFIX)) { "bad blob" }
        return ciphertext.copyOfRange(PREFIX.size, ciphertext.size).reversedArray()
    }

    private companion object {
        val PREFIX = "FAKE-SEAL:".toByteArray()
    }
}

class CredentialStoreTest {
    private lateinit var dir: File
    private val cipher = PrefixCipher()
    private val credential = StoredCredential("192.168.1.10", 8642, "sentinel-bearer-value-123")

    @Before
    fun setUp() {
        dir = Files.createTempDirectory("vault-test").toFile()
    }

    @After
    fun tearDown() {
        dir.deleteRecursively()
    }

    private fun store() = CredentialStore(cipher, dir)

    @Test
    fun roundTrip() {
        val store = store()
        assertTrue(store.save(credential))
        assertEquals(credential, store.load())
    }

    @Test
    fun loadIsNullWhenAbsent() {
        assertNull(store().load())
    }

    @Test
    fun corruptBlobLoadsAsNull() {
        File(dir, CredentialStore.BLOB_NAME).writeBytes(byteArrayOf(1, 2, 3, 4))
        assertNull(store().load())
    }

    @Test
    fun sealedButUnparseableLoadsAsNull() {
        File(dir, CredentialStore.BLOB_NAME).writeBytes(cipher.encrypt("not-a-credential".toByteArray()))
        assertNull(store().load())
    }

    @Test
    fun failedSavePreservesPreviousBlob() {
        val store = store()
        assertTrue(store.save(credential))
        val before = File(dir, CredentialStore.BLOB_NAME).readBytes()
        cipher.failEncrypt = true
        assertFalse(store.save(StoredCredential("other.local", 9000, "another-bearer-value")))
        assertArrayEquals(before, File(dir, CredentialStore.BLOB_NAME).readBytes())
        assertEquals(credential, store.load())
    }

    @Test
    fun overwriteReplacesBlob() {
        val store = store()
        store.save(credential)
        val next = StoredCredential("mac.local", 8642, "replacement-bearer-value")
        assertTrue(store.save(next))
        assertEquals(next, store.load())
    }

    @Test
    fun clearIsIdempotent() {
        val store = store()
        store.save(credential)
        store.clear()
        store.clear()
        assertNull(store.load())
        assertFalse(File(dir, CredentialStore.BLOB_NAME).exists())
    }

    @Test
    fun noPlaintextInStoredBytes() {
        store().save(credential)
        val raw = String(File(dir, CredentialStore.BLOB_NAME).readBytes(), Charsets.ISO_8859_1)
        assertTrue(raw.startsWith("FAKE-SEAL:"))
        assertFalse(raw.contains(credential.bearer))
        assertFalse(raw.contains(credential.host))
    }

    @Test
    fun s03R001CorruptedSealedPayloadLoadsAsNull() {
        val store = store()
        assertTrue(store.save(credential))
        val file = File(dir, CredentialStore.BLOB_NAME)
        val bytes = file.readBytes()
        // Corrupt a payload byte so it falls outside the base64 alphabet: decode must fail closed.
        // (Bit-flip authentication itself is the real AES-GCM cipher's job — see AndroidKeystoreCipher;
        // this double has no tag, so tamper coverage here targets structural corruption.)
        val middle = bytes.size / 2
        bytes[middle] = bytes[middle].toInt().xor(0xFF).toByte()
        file.writeBytes(bytes)
        assertNull(store.load())
    }

    @Test
    fun s03R001SaveAfterTamperRecoversAFreshCredential() {
        val store = store()
        assertTrue(store.save(credential))
        val file = File(dir, CredentialStore.BLOB_NAME)
        val bytes = file.readBytes()
        // Corrupt a payload byte outside the base64 alphabet: decode fails closed…
        val middle = bytes.size / 2
        bytes[middle] = bytes[middle].toInt().xor(0xFF).toByte()
        file.writeBytes(bytes)
        assertNull(store.load())

        // …and a subsequent save replaces the dead blob outright.
        val replacement = StoredCredential("recovered.lan", 9000, "rotated-bearer-value")
        assertTrue(store.save(replacement))
        assertEquals(replacement, store.load())
    }
}
