package com.horizon.core.network

import java.io.IOException
import java.net.ConnectException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import javax.net.ssl.SSLException
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertIs

private const val TOKEN_FIXTURE = "fixture-credential-0001"
private const val AUTH_HEADER = "Authorization"
private const val STATUS_OK = 200
private const val STATUS_UNAUTHORIZED = 401
private const val STATUS_FORBIDDEN = 403
private const val STATUS_SERVER_ERROR = 500

class GatewayClientTest {
    private class RecordingTransport(
        private val status: Int,
        private val failure: IOException? = null,
    ) : HttpTransport {
        var lastUrl: String? = null
        var lastHeaders: Map<String, String> = emptyMap()

        override fun get(
            url: String,
            headers: Map<String, String>,
        ): Int {
            lastUrl = url
            lastHeaders = headers
            failure?.let { throw it }
            return status
        }
    }

    @Test
    fun healthProbeSendsTheBearerAuthorizationHeader() {
        val transport = RecordingTransport(status = STATUS_OK)
        val outcome = GatewayClient(transport).probeHealth("https://mac.local:8642", TOKEN_FIXTURE)
        assertIs<ProbeOutcome.Connected>(outcome)
        assertEquals("https://mac.local:8642/v1/health", transport.lastUrl)
        assertEquals("Bearer $TOKEN_FIXTURE", transport.lastHeaders[AUTH_HEADER])
    }

    @Test
    fun onlyUnauthorizedStatusMapsToUnauthorized() {
        val unauthorized = GatewayClient(RecordingTransport(status = STATUS_UNAUTHORIZED))
        assertIs<ProbeOutcome.Unauthorized>(unauthorized.probeHealth("https://mac.local:8642", TOKEN_FIXTURE))
        val forbidden = GatewayClient(RecordingTransport(status = STATUS_FORBIDDEN))
        val outcome = forbidden.probeHealth("https://mac.local:8642", TOKEN_FIXTURE)
        assertIs<ProbeOutcome.UnexpectedStatus>(outcome)
        assertEquals(STATUS_FORBIDDEN, outcome.statusCode)
    }

    @Test
    fun unexpectedStatusesAreReportedHonestly() {
        val outcome =
            GatewayClient(RecordingTransport(status = STATUS_SERVER_ERROR))
                .probeHealth("https://mac.local:8642", TOKEN_FIXTURE)
        assertIs<ProbeOutcome.UnexpectedStatus>(outcome)
        assertEquals(STATUS_SERVER_ERROR, outcome.statusCode)
    }

    @Test
    fun ioFailuresBecomeUnreachableWithoutLeakingTheToken() {
        val transport =
            RecordingTransport(
                status = STATUS_OK,
                failure = IOException("connection refused for $TOKEN_FIXTURE"),
            )
        val outcome = GatewayClient(transport).probeHealth("https://mac.local:8642", TOKEN_FIXTURE)
        assertIs<ProbeOutcome.Unreachable>(outcome)
        assertEquals("Network error", outcome.detail)
        assertFalse(outcome.detail.contains(TOKEN_FIXTURE))
        assertFalse(outcome.toString().contains(TOKEN_FIXTURE))
    }

    @Test
    fun ioFailureSubtypesExposeOnlySanitizedReachabilityMetadata() {
        val issues =
            mapOf(
                UnknownHostException(TOKEN_FIXTURE) to ReachabilityIssue.DNS,
                ConnectException(TOKEN_FIXTURE) to ReachabilityIssue.CONNECTION_REFUSED,
                SocketTimeoutException(TOKEN_FIXTURE) to ReachabilityIssue.TIMEOUT,
                SSLException(TOKEN_FIXTURE) to ReachabilityIssue.TLS,
                IOException(TOKEN_FIXTURE) to ReachabilityIssue.NETWORK,
            )
        issues.forEach { (failure, issue) ->
            val client = GatewayClient(HttpTransport { _, _ -> throw failure })
            val outcome = assertIs<ProbeOutcome.Unreachable>(client.probePairedGateway("https://mac.local:8642"))
            assertEquals(issue, outcome.issue)
            assertEquals(ProbeOutcome.Unreachable("Network error"), outcome)
            assertFalse(outcome.toString().contains(TOKEN_FIXTURE))
        }
    }
}
