package com.horizon.core.session

/**
 * Persistence boundary for [StoredCredential].
 *
 * Implemented by :core:storage over an Android Keystore-sealed file; unit tests and
 * previews inject fakes. Implementations must never log plaintext credential material.
 */
interface CredentialVault {
    /** Returns the stored credential, or null when nothing valid is stored. */
    fun load(): StoredCredential?

    /** Persists [credential]; returns false when the write failed (previous value kept). */
    fun save(credential: StoredCredential): Boolean

    /** Removes any stored credential. */
    fun clear()
}
