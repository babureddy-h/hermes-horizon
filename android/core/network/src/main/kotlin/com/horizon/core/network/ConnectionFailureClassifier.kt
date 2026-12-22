package com.horizon.core.network

/** User-facing classifications for a gateway probe (S07 #15, R-005). */
enum class FailureCategory {
    TOKEN_REFUSED,
    CONFIG_ALLOWLIST,
    MAC_UNREACHABLE,
    GATEWAY_DOWN,
    TIMEOUT,
    SLOW_CONNECTION,
    GENERIC,
}

/** Fixed wording and recovery guidance for a probe category (S07 #15, R-005). */
data class ConnectionFailureReport(val category: FailureCategory, val message: String, val steps: List<String>)

/** Result of a one-shot connection test, with no report when healthy (S07 #15, R-005). */
data class ConnectionTestResult(val report: ConnectionFailureReport?)

/** Converts probe outcomes to fixed user-facing reports (S07 #15, R-005). */
object ConnectionFailureClassifier {
    fun classify(
        outcome: ProbeOutcome,
        latencyMillis: Long,
        slowThresholdMillis: Long = SLOW_THRESHOLD_MILLIS,
    ): ConnectionFailureReport? =
        when (outcome) {
            ProbeOutcome.Connected -> SLOW.takeIf { latencyMillis > slowThresholdMillis }
            ProbeOutcome.Unauthorized -> REFUSED
            is ProbeOutcome.UnexpectedStatus -> if (outcome.statusCode == FORBIDDEN_STATUS) ALLOWLIST else UNHEALTHY
            is ProbeOutcome.Unreachable -> unreachable(outcome.issue)
            ProbeOutcome.TrafficHalted -> HALTED
        }

    private fun unreachable(issue: ReachabilityIssue): ConnectionFailureReport =
        when (issue) {
            ReachabilityIssue.DNS -> DNS
            ReachabilityIssue.CONNECTION_REFUSED -> NOT_RUNNING
            ReachabilityIssue.TIMEOUT -> TIMEOUT
            ReachabilityIssue.NETWORK -> NETWORK
            ReachabilityIssue.TLS, ReachabilityIssue.UNKNOWN -> GENERIC
        }

    private const val FORBIDDEN_STATUS = 403
    private val MAC_STEPS =
        listOf(
            "Make sure your Mac is on",
            "Confirm both devices share the same network",
            "Check the gateway address in Settings",
        )
    private val SLOW =
        ConnectionFailureReport(
            FailureCategory.SLOW_CONNECTION,
            "Connected, but the gateway responded slowly.",
            listOf("Check that your Mac isn't overloaded", "A weak Wi-Fi link can slow the connection"),
        )
    private val REFUSED =
        ConnectionFailureReport(
            FailureCategory.TOKEN_REFUSED,
            "Your access token was declined.",
            listOf("Re-enter your access token in Settings", "The gateway may require a fresh token"),
        )
    private val ALLOWLIST =
        ConnectionFailureReport(
            FailureCategory.CONFIG_ALLOWLIST,
            "The gateway settings or allow-list declined this device.",
            listOf("Check that this phone is on the gateway allow-list", "Review the gateway configuration"),
        )
    private val UNHEALTHY =
        ConnectionFailureReport(
            FailureCategory.GATEWAY_DOWN,
            "Your Mac is reachable but the Horizon gateway isn't healthy.",
            listOf("Restart the Horizon gateway on your Mac", "Check the gateway logs for errors"),
        )
    private val DNS =
        ConnectionFailureReport(FailureCategory.MAC_UNREACHABLE, "Can't find your Mac on the network.", MAC_STEPS)
    private val NETWORK =
        ConnectionFailureReport(FailureCategory.MAC_UNREACHABLE, "Can't reach your Mac on the network.", MAC_STEPS)
    private val NOT_RUNNING =
        ConnectionFailureReport(
            FailureCategory.GATEWAY_DOWN,
            "Your Mac is reachable but the Horizon gateway isn't running.",
            listOf("Start the Horizon gateway on your Mac", "Check it listens on the configured port"),
        )
    private val TIMEOUT =
        ConnectionFailureReport(
            FailureCategory.TIMEOUT,
            "The connection timed out.",
            listOf("Your Mac may be asleep or busy", "Check that the firewall allows Horizon"),
        )
    private val GENERIC =
        ConnectionFailureReport(
            FailureCategory.GENERIC,
            "Can't reach your Mac.",
            listOf("Check your Mac's network connection", "Verify the gateway address and port in Settings"),
        )
    private val HALTED =
        ConnectionFailureReport(
            FailureCategory.GENERIC,
            "Can't test the connection right now.",
            listOf("Finish pairing in Settings first"),
        )
}
