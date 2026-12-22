package com.horizon.core.storage

import android.content.Context
import com.horizon.core.session.CredentialVault
import com.horizon.core.session.StoredCredential
import java.io.File
import java.util.Base64

/**
 * [CredentialVault] backed by a single cipher-sealed file in [blobDir].
 *
 * All operations are synchronous and blocking: callers must dispatch to IO.
 * A failed [save] always leaves the previous blob untouched (write to a sibling temp
 * file, then atomic rename). [load] never throws: a missing, undecryptable or
 * unparseable blob yields null. Nothing here logs credential material.
 *
 * Plaintext layout (UTF-8, before sealing): base64(host) . base64(port) . base64(bearer).
 * The port is carried as a third field because [StoredCredential] holds one.
 */
class CredentialStore(
    private val cipher: SecretCipher,
    private val blobDir: File,
) : CredentialVault {
    private val blobFile: File get() = File(blobDir, BLOB_NAME)
    private val tempFile: File get() = File(blobDir, TEMP_NAME)

    @Suppress("TooGenericExceptionCaught", "SwallowedException")
    @Synchronized
    override fun load(): StoredCredential? =
        try {
            val file = blobFile
            if (!file.isFile) {
                null
            } else {
                decode(String(cipher.decrypt(file.readBytes()), Charsets.UTF_8))
            }
        } catch (ignored: Exception) {
            null
        }

    @Suppress("TooGenericExceptionCaught", "SwallowedException")
    @Synchronized
    override fun save(credential: StoredCredential): Boolean {
        val temp = tempFile
        return try {
            blobDir.mkdirs()
            val sealed = cipher.encrypt(encode(credential).toByteArray(Charsets.UTF_8))
            temp.writeBytes(sealed)
            val moved =
                java.nio.file.Files
                    .move(
                        temp.toPath(),
                        blobFile.toPath(),
                        java.nio.file.StandardCopyOption.ATOMIC_MOVE,
                        java.nio.file.StandardCopyOption.REPLACE_EXISTING,
                    )
            moved != null
        } catch (ignored: Exception) {
            temp.delete()
            false
        }
    }

    @Synchronized
    override fun clear() {
        tempFile.delete()
        blobFile.delete()
    }

    private fun encode(credential: StoredCredential): String =
        listOf(credential.host, credential.port.toString(), credential.bearer)
            .joinToString(SEPARATOR) { field ->
                Base64.getEncoder().encodeToString(field.toByteArray(Charsets.UTF_8))
            }

    private fun decode(joined: String): StoredCredential? {
        val parts = joined.split(SEPARATOR)
        if (parts.size != FIELD_COUNT) return null
        val fields = parts.map { String(Base64.getDecoder().decode(it), Charsets.UTF_8) }
        val port = fields[1].toIntOrNull()
        return if (port == null || fields[0].isEmpty() || fields[2].isEmpty()) {
            null
        } else {
            StoredCredential(host = fields[0], port = port, bearer = fields[2])
        }
    }

    companion object {
        const val BLOB_NAME = "horizon_credential.blob"
        private const val TEMP_NAME = "horizon_credential.blob.tmp"
        private const val SEPARATOR = "."
        private const val FIELD_COUNT = 3

        /** Production factory: blob lives in the app-private files directory. */
        fun forContext(
            context: Context,
            cipher: SecretCipher,
        ): CredentialStore = CredentialStore(cipher, context.filesDir)
    }
}
