package com.horizon.feature.lock

/**
 * Tracks whether a device credential verified during startup can satisfy app auth (D-001 r4).
 * A locked, secure startup keyguard can grant convergence once within a bounded window when
 * the app is still locked and the keyguard has unlocked. Prompt rendering leaves eligibility
 * intact. The first prompt callback ends eligibility for this arming.
 * The last suppression reason supports bounded re-evaluation after a stale keyguard read (r5c).
 *
 * @param eventLog Observability sink for sanitised lifecycle event lines. It never receives
 * credential material and defaults to a no-op so JVM unit tests are unaffected.
 */
internal class DeviceCredentialConvergence(
    private val isKeyguardLocked: () -> Boolean,
    private val nowMillis: () -> Long = System::currentTimeMillis,
    private val eventLog: (String) -> Unit = { },
) {
    /** Creates a tracker using the default clock and event sink. */
    constructor(isKeyguardLocked: () -> Boolean) : this(isKeyguardLocked, System::currentTimeMillis)

    private var armed = false
    private var armedAtMillis = 0L
    private var promptInteracted = false
    private var windowCloseLogged = false

    /** Reason the last evaluation was refused, or NONE if it succeeded or never ran. */
    var lastSuppression: ConvergenceSuppression = ConvergenceSuppression.NONE
        private set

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
        if (armed && !promptInteracted) eventLog("event=discharge reason=replaced_by_rearm")
        eventLog(
            "event=arm_request keyguard_locked=$keyguardLocked keyguard_secure=$keyguardSecure" +
                " startup_millis=$startupMillis prior_armed=$armed",
        )
        armed = keyguardLocked && keyguardSecure
        armedAtMillis = if (armed) startupMillis else 0L
        promptInteracted = false
        windowCloseLogged = false
        val reason =
            when {
                !keyguardLocked -> "keyguard_not_locked"
                !keyguardSecure -> "keyguard_insecure"
                else -> "credential_keyguard"
            }
        eventLog("event=arm_decision armed=$armed reason=$reason")
        if (armed) {
            eventLog("event=window_open startup_millis=$startupMillis window_millis=$CONVERGENCE_WINDOW_MILLIS")
        }
    }

    /** Whether the startup snapshot allows convergence. */
    val isArmed: Boolean get() = armed

    /** Rendering a prompt leaves convergence eligibility intact. */
    fun notePromptSessionStarted() {
        // The first platform callback owns the transition to normal app authentication.
        eventLog("event=prompt_session_started note=platform_callback_takes_over")
    }

    /** Hands authentication over to the normal app prompt path for the rest of this arming. */
    fun notePromptAnswered() {
        promptInteracted = true
        if (armed) eventLog("event=discharge reason=prompt_answered")
    }

    /** Checks whether the current device unlock can satisfy app auth. */
    fun shouldConverge(appStillLocked: Boolean): Boolean {
        lastSuppression = ConvergenceSuppression.NONE
        return when {
            !armed -> suppressConverge(ConvergenceSuppression.NOT_ARMED)
            promptInteracted -> suppressConverge(ConvergenceSuppression.PROMPT_INTERACTED)
            !isWindowOpen() -> suppressConverge(ConvergenceSuppression.WINDOW_CLOSED)
            !appStillLocked -> suppressConverge(ConvergenceSuppression.APP_NOT_LOCKED)
            isKeyguardLocked() -> suppressConverge(ConvergenceSuppression.KEYGUARD_STILL_LOCKED)
            else -> true
        }
    }

    private fun isWindowOpen(): Boolean {
        val ageMillis = nowMillis() - armedAtMillis
        val open = ageMillis <= CONVERGENCE_WINDOW_MILLIS
        if (!open && !windowCloseLogged) {
            windowCloseLogged = true
            eventLog("event=window_closed reason=expired age_millis=$ageMillis")
        }
        return open
    }

    private fun suppressConverge(suppression: ConvergenceSuppression): Boolean {
        lastSuppression = suppression
        val reason = suppression.name.lowercase()
        eventLog("event=converge_suppressed reason=$reason armed=$armed prompt_interacted=$promptInteracted")
        return false
    }

    /** Consumes an eligible device unlock once. */
    fun consume(appStillLocked: Boolean): Boolean {
        if (!shouldConverge(appStillLocked)) return false
        val ageMillis = nowMillis() - armedAtMillis
        eventLog("event=credential_consumed age_millis=$ageMillis window_millis=$CONVERGENCE_WINDOW_MILLIS")
        eventLog("event=window_closed reason=consumed age_millis=$ageMillis")
        windowCloseLogged = true
        eventLog("event=discharge reason=credential_consumed")
        armed = false
        return true
    }

    /** Clears eligibility for device credential convergence. */
    fun disarm() {
        val wasArmed = armed
        armed = false
        if (wasArmed) {
            eventLog("event=window_closed reason=manual_disarm age_millis=${nowMillis() - armedAtMillis}")
            eventLog("event=discharge reason=manual_disarm")
        }
    }

    companion object {
        /** Logcat tag for the convergence lifecycle. */
        const val LOG_TAG = "DeviceCredentialConvergence"

        // Run 111 saw ~1.4–3 s of skew (keyguard gone at 16:34:09.575, prompt rendered at
        // 16:34:10.977, and the card cites a ~3 s render delay). 30 s gives at least 10× margin
        // and covers slow cold-start-to-PIN entry under harness variance while capping the age
        // of a state-sampled unlock from the same cold-start auth session. ACTION_USER_PRESENT
        // remains the primary, inherently fresh trigger.
        const val CONVERGENCE_WINDOW_MILLIS = 30_000L
    }
}

/** Structured reasons a convergence evaluation was refused (D-001 r5c). */
internal enum class ConvergenceSuppression {
    NONE,
    NOT_ARMED,
    PROMPT_INTERACTED,
    WINDOW_CLOSED,
    APP_NOT_LOCKED,
    KEYGUARD_STILL_LOCKED,
}
