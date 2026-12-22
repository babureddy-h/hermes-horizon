package com.horizon.core.storage

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * AES-256-GCM [SecretCipher] whose key lives in the AndroidKeyStore and never leaves it.
 *
 * Blob layout: 1 version byte, 12-byte IV, then ciphertext followed by the GCM tag.
 * No user-authentication requirement is set on the key: biometric gating is an
 * app-level concern owned by :feature:lock. Blocking; call from an IO dispatcher.
 */
class AndroidKeystoreCipher(
    private val alias: String = KEY_ALIAS,
) : SecretCipher {
    override fun encrypt(plaintext: ByteArray): ByteArray {
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, obtainKey())
        val iv = cipher.iv
        check(iv.size == IV_LENGTH) { "Unexpected IV length" }
        val sealed = cipher.doFinal(plaintext)
        return ByteArray(HEADER_LENGTH + sealed.size).also { out ->
            out[0] = VERSION
            iv.copyInto(out, destinationOffset = 1)
            sealed.copyInto(out, destinationOffset = HEADER_LENGTH)
        }
    }

    override fun decrypt(ciphertext: ByteArray): ByteArray {
        require(ciphertext.size > HEADER_LENGTH && ciphertext[0] == VERSION) { "Unsupported blob" }
        val iv = ciphertext.copyOfRange(1, HEADER_LENGTH)
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.DECRYPT_MODE, obtainKey(), GCMParameterSpec(TAG_LENGTH_BITS, iv))
        return cipher.doFinal(ciphertext, HEADER_LENGTH, ciphertext.size - HEADER_LENGTH)
    }

    private fun obtainKey(): SecretKey {
        val keyStore = KeyStore.getInstance(PROVIDER).apply { load(null) }
        (keyStore.getKey(alias, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, PROVIDER)
        generator.init(
            KeyGenParameterSpec
                .Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(KEY_SIZE_BITS)
                .build(),
        )
        return generator.generateKey()
    }

    companion object {
        const val KEY_ALIAS = "horizon_gateway_credentials"

        private const val PROVIDER = "AndroidKeyStore"
        private const val TRANSFORMATION = "AES/GCM/NoPadding"
        private const val VERSION: Byte = 1
        private const val IV_LENGTH = 12
        private const val HEADER_LENGTH = 1 + IV_LENGTH
        private const val TAG_LENGTH_BITS = 128
        private const val KEY_SIZE_BITS = 256
    }
}
