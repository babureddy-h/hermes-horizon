package com.horizon.feature.onboarding

import com.horizon.core.network.HostValidator
import com.horizon.core.session.SessionController
import com.horizon.core.session.StoredCredential
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * Logic behind the lockout re-entry screen (S05 #13): after a gateway 401 the user either
 * re-enters the credential ([save]) or wipes everything and starts over ([clear]).
 * Results carry no token material.
 */
class ReEntryCoordinator(
    private val controller: SessionController,
    private val ioDispatcher: CoroutineDispatcher = Dispatchers.IO,
    private val saveCredential: suspend (StoredCredential) -> Boolean = controller::markPaired,
) {
    sealed interface SaveResult {
        /** Credential stored; the session is PAIRED again and traffic resumes. */
        data object Saved : SaveResult

        /** Host or token failed validation; nothing was stored. */
        data class Invalid(val hostError: String?, val tokenError: String?) : SaveResult

        /** The vault refused the write; the session stays locked out. */
        data object StoreFailed : SaveResult
    }

    /** Host to pre-fill: the last known good address, never a token. */
    fun prefilledHost(): String {
        val host = controller.knownHostOrNull().orEmpty()
        val port = controller.knownPort()
        return if (port == null || port == HostValidator.PORT_HINT) host else "$host:$port"
    }

    suspend fun save(
        host: String,
        token: String,
    ): SaveResult {
        val valid =
            when (val result = SetupValidation.validate(host, token)) {
                is SetupValidation.Result.Ok -> result
                is SetupValidation.Result.Invalid -> return SaveResult.Invalid(result.hostError, result.tokenError)
            }
        val saved =
            withContext(ioDispatcher) {
                saveCredential(StoredCredential(valid.host, valid.port, valid.token))
            }
        return if (saved) SaveResult.Saved else SaveResult.StoreFailed
    }

    /** Clears the credential entirely: UNPAIRED, so the app routes to first-run setup. */
    suspend fun clear() {
        withContext(ioDispatcher) { controller.forget() }
    }
}
