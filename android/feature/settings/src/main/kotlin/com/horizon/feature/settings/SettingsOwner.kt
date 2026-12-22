package com.horizon.feature.settings

import com.horizon.core.network.ConnectionTestResult
import com.horizon.core.session.CredentialVault
import com.horizon.core.session.MeshAccessController
import com.horizon.core.session.SessionControllerOwner

/**
 * Application-scoped collaborators the settings flow needs, mirroring SetupOwner.
 * The Application implements it; view models resolve it from the Application context.
 */
interface SettingsOwner : SessionControllerOwner {
    /** Owner mesh consent (Step 3.2:2 / Batch B002, R-008). */
    val meshAccessController: MeshAccessController

    /** The same vault backing the session controller; used for post-write read-back. */
    val vault: CredentialVault

    /** Runs one classified probe of the stored gateway (S07 #15, R-005). */
    suspend fun runConnectionTest(): ConnectionTestResult
}
