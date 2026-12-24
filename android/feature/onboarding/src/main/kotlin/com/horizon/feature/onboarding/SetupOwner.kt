package com.horizon.feature.onboarding

import com.horizon.core.network.ProbeOutcome
import com.horizon.core.session.SessionControllerOwner
import com.horizon.core.session.StoredCredential

/**
 * Application-scoped collaborators the setup flow needs, mirroring AuthControllerOwner.
 * The Application implements it; view models resolve it from the Application context.
 */
interface SetupOwner : SessionControllerOwner {
    suspend fun saveCredential(credential: StoredCredential): Boolean = sessionController.markPaired(credential)

    /**
     * Advisory reachability probe. [host] is the address as entered (optionally with port).
     * Blocking network I/O is acceptable: callers run it on an IO dispatcher.
     */
    suspend fun verifyConnection(
        host: String,
        token: String,
    ): ProbeOutcome
}
