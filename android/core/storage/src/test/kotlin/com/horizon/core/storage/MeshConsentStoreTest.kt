package com.horizon.core.storage

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class MeshConsentStoreTest {
    @get:Rule
    val folder = TemporaryFolder()

    private val cipher =
        object : SecretCipher {
            override fun encrypt(plaintext: ByteArray): ByteArray = byteArrayOf(1) + plaintext

            override fun decrypt(ciphertext: ByteArray): ByteArray {
                require(ciphertext.size == 2 && ciphertext.first() == 1.toByte())
                return ciphertext.copyOfRange(1, ciphertext.size)
            }
        }

    @Test
    fun absentConsentDefaultsOff() {
        assertFalse(store().loadEnabled())
    }

    @Test
    fun trueAndFalseRoundTripAcrossInstances() {
        store().saveEnabled(true)
        assertTrue(store().loadEnabled())
        store().saveEnabled(false)
        assertFalse(store().loadEnabled())
    }

    @Test
    fun corruptBlobDefaultsOff() {
        store().saveEnabled(true)
        File(folder.root, "horizon_mesh_consent.blob").writeBytes(byteArrayOf())
        assertFalse(store().loadEnabled())
    }

    @Test
    fun clearingConsentDefaultsOff() {
        store().saveEnabled(true)
        store().clear()
        assertFalse(store().loadEnabled())
    }

    private fun store() = MeshConsentStore(folder.root, cipher)
}
