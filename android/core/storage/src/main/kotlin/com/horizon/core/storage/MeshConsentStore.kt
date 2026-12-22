package com.horizon.core.storage

import android.content.Context
import com.horizon.core.session.MeshConsentVault
import java.io.File
import java.nio.file.Files

/** Stores mesh consent in an app-private sealed blob (Step 3.2:2 / Batch B002, R-008). */
class MeshConsentStore internal constructor(
    private val blobDir: File,
    private val cipher: SecretCipher,
) : MeshConsentVault {
    /** Uses the app-private files directory (Step 3.2:2 / Batch B002, R-008). */
    constructor(context: Context, cipher: SecretCipher) : this(context.filesDir, cipher)

    private val blobFile: File get() = File(blobDir, BLOB_NAME)

    @Synchronized
    override fun loadEnabled(): Boolean =
        runCatching {
            blobFile.isFile && cipher.decrypt(blobFile.readBytes()).contentEquals(ENABLED)
        }.getOrDefault(false)

    @Synchronized
    override fun saveEnabled(enabled: Boolean) {
        writeSealedBlob(blobFile, cipher, if (enabled) ENABLED.copyOf() else DISABLED.copyOf())
    }

    @Synchronized
    override fun clear() {
        Files.deleteIfExists(blobFile.toPath())
    }

    private companion object {
        const val BLOB_NAME = "horizon_mesh_consent.blob"
        val ENABLED = byteArrayOf('1'.code.toByte())
        val DISABLED = byteArrayOf('0'.code.toByte())
    }
}
