package com.horizon.feature.lock

/**
 * Captures the keyguard state in Application.onCreate so arming is independent of composition.
 * Compose constructs [BiometricAuth] lazily, which can occur after the keyguard has dismissed
 * as seen in run 111. The single app process records its startup state once in practice.
 */
object ColdStartKeyguardSnapshot {
    /** Logcat tag for startup keyguard samples. */
    const val LOG_TAG = "ColdStartKeyguardSnapshot"

    private const val NO_SAMPLE_MILLIS = -1L

    @Volatile
    private var eventSink: ((String) -> Unit)? = null

    @Volatile
    var lockedAtProcessStart: Boolean? = null
        private set

    @Volatile
    var secureAtProcessStart: Boolean? = null
        private set

    val hasRecord: Boolean get() = lockedAtProcessStart != null && secureAtProcessStart != null

    /** Installs the Application's observability sink before the first sample. Null removes it. */
    fun setEventSink(sink: ((String) -> Unit)?) {
        eventSink = sink
        sink?.invoke("event=sink_installed tag=$LOG_TAG")
    }

    /**
     * Records both startup values. The last write wins.
     * The event's source=application_oncreate reflects the sole production caller, Application.onCreate.
     */
    fun record(
        locked: Boolean,
        secure: Boolean,
        sampledAtMillis: Long = NO_SAMPLE_MILLIS,
    ) {
        val prevLocked = lockedAtProcessStart
        val prevSecure = secureAtProcessStart
        val hadRecord = prevLocked != null && prevSecure != null
        lockedAtProcessStart = locked
        secureAtProcessStart = secure
        eventSink?.invoke(
            "event=snapshot_sample source=application_oncreate locked=$locked secure=$secure" +
                " prev_locked=${formatPrevious(prevLocked)} prev_secure=${formatPrevious(prevSecure)}" +
                " overwrite=$hadRecord sampled_at_millis=${if (sampledAtMillis < 0) "none" else sampledAtMillis}",
        )
    }

    private fun formatPrevious(value: Boolean?): String = value?.toString() ?: "none"

    /**
     * Restores pristine state so unit-test classes sharing this singleton cannot leak state.
     * Used only by tests.
     */
    internal fun resetForTests() {
        lockedAtProcessStart = null
        secureAtProcessStart = null
        eventSink = null
    }
}
