package com.horizon.feature.settings

import com.horizon.core.session.CredentialVault
import com.horizon.core.session.SessionController
import com.horizon.core.session.StoredCredential
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * Save-and-verify engine for host edits. The stored bearer is passed through untouched;
 * any failed or unverifiable write restores the previous credential in memory and storage.
 */
class HostSaveCoordinator(
    private val controller: SessionController,
    private val vault: CredentialVault,
) {
    /** Outcome of [saveHost]; carries no credential material. */
    sealed interface Result {
        /** New host persisted and verified by read-back. */
        data object Saved : Result

        /** Write refused; previous credential intact in memory and storage. */
        data object SaveFailed : Result

        /** Post-write read-back mismatch; previous credential re-applied everywhere. */
        data object RolledBack : Result

        /** Read-back mismatch AND restore failed — surface the loudest message. */
        data object RestoreFailed : Result

        /** Nothing stored to edit (should not be reachable from settings). */
        data object NoStoredCredential : Result
    }

    suspend fun saveHost(
        newHost: String,
        newPort: Int,
    ): Result =
        withContext(Dispatchers.IO) {
            val previous = runCatching { vault.load() }.getOrNull() ?: return@withContext Result.NoStoredCredential
            val candidate = StoredCredential(newHost, newPort, previous.bearer)
            val saved = runCatching { controller.markPaired(candidate) }.getOrDefault(false)
            if (!saved) return@withContext Result.SaveFailed
            val check = runCatching { vault.load() }.getOrNull()
            if (check != null && check.host == newHost && check.port == newPort) {
                Result.Saved
            } else {
                val restored = runCatching { controller.markPaired(previous) }.getOrDefault(false)
                if (restored) Result.RolledBack else Result.RestoreFailed
            }
        }
}
