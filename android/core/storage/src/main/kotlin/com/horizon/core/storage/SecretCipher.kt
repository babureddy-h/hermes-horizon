package com.horizon.core.storage

/**
 * Seam over the symmetric cipher that seals the credential blob.
 *
 * The production implementation is [AndroidKeystoreCipher]; JVM unit tests inject a fake.
 * Both operations are blocking and must run on an IO dispatcher. Implementations must
 * never log key, plaintext or ciphertext bytes.
 */
interface SecretCipher {
    fun encrypt(plaintext: ByteArray): ByteArray

    fun decrypt(ciphertext: ByteArray): ByteArray
}
