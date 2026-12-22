package com.horizon.core.network

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull

class ConnectionFailureClassifierTest {
    @Test
    fun healthyAndSlowResponsesUseTheLatencyThreshold() {
        assertNull(ConnectionFailureClassifier.classify(ProbeOutcome.Connected, 2_000))
        val slow = assertNotNull(ConnectionFailureClassifier.classify(ProbeOutcome.Connected, 2_001))
        assertEquals(FailureCategory.SLOW_CONNECTION, slow.category)
        assertEquals("Connected, but the gateway responded slowly.", slow.message)
        assertEquals(
            listOf("Check that your Mac isn't overloaded", "A weak Wi-Fi link can slow the connection"),
            slow.steps,
        )
    }

    @Test
    fun responseCategoriesGiveSpecificGuidance() {
        assertReport(
            ProbeOutcome.Unauthorized,
            FailureCategory.TOKEN_REFUSED,
            "Your access token was declined.",
            "Re-enter your access token in Settings",
        )
        assertReport(
            ProbeOutcome.UnexpectedStatus(403),
            FailureCategory.CONFIG_ALLOWLIST,
            "The gateway settings or allow-list declined this device.",
            "Check that this phone is on the gateway allow-list",
        )
        assertReport(
            ProbeOutcome.UnexpectedStatus(587),
            FailureCategory.GATEWAY_DOWN,
            "Your Mac is reachable but the Horizon gateway isn't healthy.",
            "Restart the Horizon gateway on your Mac",
        )
        assertReport(
            ProbeOutcome.TrafficHalted,
            FailureCategory.GENERIC,
            "Can't test the connection right now.",
            "Finish pairing in Settings first",
        )
    }

    @Test
    fun unreachableCategoriesGiveSpecificGuidance() {
        assertUnreachable(ReachabilityIssue.DNS, FailureCategory.MAC_UNREACHABLE, "Can't find your Mac on the network.")
        assertUnreachable(
            ReachabilityIssue.NETWORK,
            FailureCategory.MAC_UNREACHABLE,
            "Can't reach your Mac on the network.",
        )
        assertUnreachable(
            ReachabilityIssue.CONNECTION_REFUSED,
            FailureCategory.GATEWAY_DOWN,
            "Your Mac is reachable but the Horizon gateway isn't running.",
        )
        assertUnreachable(ReachabilityIssue.TIMEOUT, FailureCategory.TIMEOUT, "The connection timed out.")
        listOf(ReachabilityIssue.TLS, ReachabilityIssue.UNKNOWN).forEach {
            assertUnreachable(it, FailureCategory.GENERIC, "Can't reach your Mac.")
            assertReport(
                ProbeOutcome.Unreachable(HOSTILE_DETAIL, it),
                FailureCategory.GENERIC,
                "Can't reach your Mac.",
                "Verify the gateway address and port in Settings",
            )
        }
    }

    private fun assertUnreachable(
        issue: ReachabilityIssue,
        category: FailureCategory,
        message: String,
    ) {
        val outcome = ProbeOutcome.Unreachable(HOSTILE_DETAIL, issue)
        val report = assertNotNull(ConnectionFailureClassifier.classify(outcome, 0))
        assertEquals(category, report.category)
        assertEquals(message, report.message)
        assertEquals(report, ConnectionFailureClassifier.classify(outcome.copy(detail = "Network error"), 0))
        assertSafe(report)
    }

    private fun assertReport(
        outcome: ProbeOutcome,
        category: FailureCategory,
        message: String,
        step: String,
    ) {
        val report = assertNotNull(ConnectionFailureClassifier.classify(outcome, 0))
        assertEquals(category, report.category)
        assertEquals(message, report.message)
        assertEquals(true, step in report.steps)
        assertSafe(report)
    }

    private fun assertSafe(report: ConnectionFailureReport) {
        val visible = (listOf(report.message) + report.steps).joinToString()
        listOf("Network error", "401", "403", "587", "Bearer", "https://", HOSTILE_DETAIL).forEach {
            assertFalse(visible.contains(it))
        }
    }

    private companion object {
        const val HOSTILE_DETAIL = "Bearer fake-marker at https://example.invalid with 587"
    }
}
