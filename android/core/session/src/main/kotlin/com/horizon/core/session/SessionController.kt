package com.horizon.core.session

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/** Cold-start session position of the app relative to the gateway credential. */
enum class SessionState {
    /** Nothing read from the vault yet. */
    UNKNOWN,

    /** No valid credential stored: first-run setup is required. */
    UNPAIRED,

    /** A valid credential is stored and loaded; normal operation. */
    PAIRED,

    /** The gateway answered HTTP 401: credential invalidated, re-entry required. */
    LOCKED_OUT,
}

/**
 * Single source of truth for the pairing session (Step 3.1:2 / Batch B002, R-001..R-003).
 *
 * Holds the in-memory bearer credential for the live session and mirrors it into
 * [state] so the UI can route: UNKNOWN -> preparing, UNPAIRED -> setup,
 * PAIRED -> connected home, LOCKED_OUT -> credential re-entry after a 401.
 *
 * Vault operations touch disk and the keystore, so callers must invoke [restore],
 * [markPaired], [onUnauthorized] and [forget] from an IO dispatcher. StateFlow
 * emission is thread-safe.
 */
class SessionController(
    private val vault: CredentialVault,
) {
    private val _state = MutableStateFlow(SessionState.UNKNOWN)

    /** Current session position; observed by the app shell for cold-start routing. */
    val state: StateFlow<SessionState> = _state.asStateFlow()

    /** In-memory bearer for the live session; dropped immediately on lockout. Never logged. */
    @Volatile
    private var activeBearer: String? = null

    /** Last known good host, kept so re-entry does not lose the address after a 401. */
    @Volatile
    private var lastKnownHost: String? = null

    /** Last known good port, kept alongside [lastKnownHost] for the same reason. */
    @Volatile
    private var lastKnownPort: Int? = null

    /** Reads persisted credentials; a missing or unreadable vault means UNPAIRED. */
    fun restore() {
        val loadResult = runCatching { vault.load() }
        val restored = loadResult.getOrNull()
        if (loadResult.isFailure) {
            // Unreadable blob is dead: drop it so it cannot wedge future startups.
            runCatching { vault.clear() }
        }
        if (restored == null) {
            activeBearer = null
            lastKnownHost = null
            lastKnownPort = null
            _state.value = SessionState.UNPAIRED
        } else {
            activeBearer = restored.bearer
            lastKnownHost = restored.host
            lastKnownPort = restored.port
            _state.value = SessionState.PAIRED
        }
    }

    /**
     * Persists freshly verified credentials and moves the session to PAIRED.
     * Returns false when the vault refused the write; state stays untouched.
     */
    fun markPaired(credential: StoredCredential): Boolean {
        val saved = runCatching { vault.save(credential) }.getOrDefault(false)
        if (saved) {
            activeBearer = credential.bearer
            lastKnownHost = credential.host
            lastKnownPort = credential.port
            _state.value = SessionState.PAIRED
        }
        return saved
    }

    /**
     * HTTP 401 from the gateway: drop the in-memory bearer immediately, invalidate the
     * stored credential and move to LOCKED_OUT so the user must re-enter it (R-003).
     * Host and port are kept so re-entry only asks for the credential.
     */
    fun onUnauthorized() {
        activeBearer = null
        runCatching { vault.clear() }
        _state.value = SessionState.LOCKED_OUT
    }

    /** Full reset: forget the credential entirely and return to first-run setup. */
    fun forget() {
        activeBearer = null
        lastKnownHost = null
        lastKnownPort = null
        runCatching { vault.clear() }
        _state.value = SessionState.UNPAIRED
    }

    /** Bearer for authenticated gateway calls, or null when the session holds none. */
    fun bearerOrNull(): String? = activeBearer

    /** Host address from the last successful pairing, for pre-filling screens. */
    fun knownHostOrNull(): String? = lastKnownHost

    /** Port from the last successful pairing, or null when nothing is known yet. */
    fun knownPort(): Int? = lastKnownPort
}
