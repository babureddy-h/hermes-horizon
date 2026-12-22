package com.horizon.feature.lock

/**
 * Captures the keyguard state in Application.onCreate so arming is independent of composition.
 * Compose constructs [BiometricAuth] lazily, which can occur after the keyguard has dismissed
 * as seen in run 111. The single app process records its startup state once in practice.
 */
object ColdStartKeyguardSnapshot {
    @Volatile
    var lockedAtProcessStart: Boolean? = null
        private set

    @Volatile
    var secureAtProcessStart: Boolean? = null
        private set

    val hasRecord: Boolean get() = lockedAtProcessStart != null && secureAtProcessStart != null

    /** Records both startup values. The last write wins. */
    fun record(
        locked: Boolean,
        secure: Boolean,
    ) {
        lockedAtProcessStart = locked
        secureAtProcessStart = secure
    }
}
