package com.horizon.feature.lock

/**
 * Tracks whether a device credential verified during startup can satisfy app auth (D-001 r3).
 * Convergence requires a locked, secure keyguard at startup, an unanswered app prompt,
 * a still-locked app, and a keyguard that is now unlocked.
 */
internal class DeviceCredentialConvergence(
    private val isKeyguardLocked: () -> Boolean,
) {
    private var armed = false
    private var promptAnswered = false

    /** Records the cold-start keyguard state. */
    fun armIfCredentialKeyguardAtStartup(
        keyguardLocked: Boolean,
        keyguardSecure: Boolean,
    ) {
        armed = keyguardLocked && keyguardSecure
        promptAnswered = false
    }

    /** Whether the startup snapshot allows convergence. */
    val isArmed: Boolean get() = armed

    /** Starts a fresh app prompt session with no callback yet. */
    fun notePromptSessionStarted() {
        promptAnswered = false
    }

    /** Records any platform callback for the current prompt session. */
    fun notePromptAnswered() {
        promptAnswered = true
    }

    /** Checks whether the current device unlock can satisfy app auth. */
    fun shouldConverge(appStillLocked: Boolean): Boolean {
        return armed && !promptAnswered && appStillLocked && !isKeyguardLocked()
    }

    /** Consumes an eligible device unlock once. */
    fun consume(appStillLocked: Boolean): Boolean {
        if (!shouldConverge(appStillLocked)) return false
        disarm()
        return true
    }

    /** Clears eligibility for device credential convergence. */
    fun disarm() {
        armed = false
    }
}
