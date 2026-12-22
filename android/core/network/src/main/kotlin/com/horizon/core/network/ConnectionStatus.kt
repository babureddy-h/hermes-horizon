package com.horizon.core.network

/** Debounced gateway connectivity (S06 #14, R-004). */
enum class ConnectionStatus {
    UNKNOWN,
    CONNECTED,
    DEGRADED,
    OFFLINE,
}

/** One completed gateway probe and its elapsed time (S06 #14, R-004). */
data class ProbeSample(val outcome: ProbeOutcome, val latencyMillis: Long)

/** Applies connection status hysteresis without performing I/O (S06 #14, R-004). */
class DebouncedConnectionMachine(
    private val slowThresholdMillis: Long = SLOW_THRESHOLD_MILLIS,
) {
    /** Status and whether this sample completed a recovery (S06 #14, R-004). */
    data class Update(val status: ConnectionStatus, val recovered: Boolean)

    var status: ConnectionStatus = ConnectionStatus.UNKNOWN
        private set

    private var goodStreak = 0
    private var badStreak = 0

    fun reset() {
        status = ConnectionStatus.UNKNOWN
        goodStreak = 0
        badStreak = 0
    }

    fun onSample(sample: ProbeSample): Update {
        val quality = sample.quality(slowThresholdMillis)
        if (quality == ProbeQuality.PAUSE) return Update(status, recovered = false)

        goodStreak = if (quality == ProbeQuality.GOOD) (goodStreak + 1).coerceAtMost(REQUIRED_STREAK) else 0
        badStreak = if (quality == ProbeQuality.FAILURE) (badStreak + 1).coerceAtMost(REQUIRED_STREAK) else 0

        val previous = status
        status =
            when (previous) {
                ConnectionStatus.UNKNOWN -> quality.initialStatus()
                ConnectionStatus.CONNECTED ->
                    if (quality == ProbeQuality.GOOD) ConnectionStatus.CONNECTED else ConnectionStatus.DEGRADED
                ConnectionStatus.DEGRADED, ConnectionStatus.OFFLINE ->
                    when {
                        goodStreak >= REQUIRED_STREAK -> ConnectionStatus.CONNECTED
                        badStreak >= REQUIRED_STREAK -> ConnectionStatus.OFFLINE
                        else -> previous
                    }
            }
        val recovering = previous == ConnectionStatus.DEGRADED || previous == ConnectionStatus.OFFLINE
        return Update(status, recovered = recovering && status == ConnectionStatus.CONNECTED)
    }

    private companion object {
        const val REQUIRED_STREAK = 2
    }
}

internal const val SLOW_THRESHOLD_MILLIS = 2_000L

internal enum class ProbeQuality {
    GOOD,
    ANOMALY,
    FAILURE,
    PAUSE,
    ;

    fun initialStatus(): ConnectionStatus =
        when (this) {
            GOOD -> ConnectionStatus.CONNECTED
            ANOMALY -> ConnectionStatus.DEGRADED
            FAILURE -> ConnectionStatus.OFFLINE
            PAUSE -> ConnectionStatus.UNKNOWN
        }
}

internal fun ProbeSample.quality(slowThresholdMillis: Long = SLOW_THRESHOLD_MILLIS): ProbeQuality =
    when (outcome) {
        ProbeOutcome.Connected -> if (latencyMillis <= slowThresholdMillis) ProbeQuality.GOOD else ProbeQuality.ANOMALY
        is ProbeOutcome.UnexpectedStatus -> ProbeQuality.ANOMALY
        is ProbeOutcome.Unreachable, ProbeOutcome.Unauthorized -> ProbeQuality.FAILURE
        ProbeOutcome.TrafficHalted -> ProbeQuality.PAUSE
    }
