package com.horizon.feature.lock

/**
 * Tracks whether a device credential verified during startup can satisfy app auth (D-001 r4).
 * A locked, secure startup keyguard can grant convergence once within a bounded window when
 * the app is still locked and the keyguard has unlocked. Prompt rendering leaves eligibility
 * intact. The first prompt callback ends eligibility for this arming.
 */
internal class DeviceCredentialConvergence(
    private val isKeyguardLocked: () -> Boolean,
    private val nowMillis: () -> Long = System::currentTimeMillis,
) {
    constructor(isKeyguardLocked: () -> Boolean) : this(isKeyguardLocked, System::currentTimeMillis)

    private var armed = false
    private var armedAtMillis = 0L
    private var promptInteracted = false

    /** Records the cold-start keyguard state. */
    fun armIfCredentialKeyguardAtStartup(
        keyguardLocked: Boolean,
        keyguardSecure: Boolean,
    ) {
        armIfCredentialKeyguardAtStartup(keyguardLocked, keyguardSecure, nowMillis())
    }

    /** Arms with a startup timestamp in the same time base as [nowMillis]. */
    fun armIfCredentialKeyguardAtStartup(
        keyguardLocked: Boolean,
        keyguardSecure: Boolean,
        startupMillis: Long,
    ) {
        armed = keyguardLocked && keyguardSecure
        if (armed) armedAtMillis = startupMillis
        promptInteracted = false
    }

    /** Whether the startup snapshot allows convergence. */
    val isArmed: Boolean get() = armed

    /** Rendering a prompt leaves convergence eligibility intact. */
    fun notePromptSessionStarted() {
        // The first platform callback owns the transition to normal app authentication.
    }

    /** Hands authentication over to the normal app prompt path for the rest of this arming. */
    fun notePromptAnswered() {
        promptInteracted = true
    }

    /** Checks whether the current device unlock can satisfy app auth. */
    fun shouldConverge(appStillLocked: Boolean): Boolean {
        return armed && !promptInteracted && isWindowOpen() && appStillLocked && !isKeyguardLocked()
    }

    private fun isWindowOpen(): Boolean = nowMillis() - armedAtMillis <= CONVERGENCE_WINDOW_MILLIS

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

    companion object {
        // Run 111 saw ~1.4–3 s of skew (keyguard gone at 16:34:09.575, prompt rendered at
        // 16:34:10.977, and the card cites a ~3 s render delay). 30 s gives at least 10× margin
        // and covers slow cold-start-to-PIN entry under harness variance while capping the age
        // of a state-sampled unlock from the same cold-start auth session. ACTION_USER_PRESENT
        // remains the primary, inherently fresh trigger.
        const val CONVERGENCE_WINDOW_MILLIS = 30_000L
    }
}
