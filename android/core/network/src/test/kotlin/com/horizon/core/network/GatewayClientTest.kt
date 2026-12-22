package com.horizon.core.network

import java.io.IOException
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertIs
import kotlin.test.assertNull

private const val TOKEN_FIXTURE = "***"
private const val AUTH_HEADER = "***"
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

        override fun get(url: String, headers: Map<String, String>): Int {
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
    fun rejectedStatusesMapToUnauthorized() {
        val unauthorized = GatewayClient(RecordingTransport(status = STATUS_UNAUTHORIZED))
        assertIs<ProbeOutcome.Unauthorized>(unauthorized.probeHealth("https://mac.local:8642", TOKEN_FIXTURE))
        val forbidden = GatewayClient(RecordingTransport(status = STATUS_FORBIDDEN))
        assertIs<ProbeOutcome.Unauthorized>(forbidden.probeHealth("https://mac.local:8642", TOKEN_FIXTURE))
    }

    @Test
    fun unexpectedStatusesAreReportedHonestly() {
        val outcome = GatewayClient(RecordingTransport(status = STATUS_SERVER_ERROR))
            .probeHealth("https://mac.local:8642", TOKEN_FIXTURE)
        assertIs<ProbeOutcome.UnexpectedStatus>(outcome)
        assertEquals(STATUS_SERVER_ERROR, outcome.statusCode)
    }

    @Test
    fun ioFailuresBecomeUnreachableWithoutLeakingTheToken() {
        val transport = RecordingTransport(
            status = STATUS_OK,
            failure = IOException("connection refused"),
        )
        val outcome = GatewayClient(transport).probeHealth("https://mac.local:8642", TOKEN_FIXTURE)
        assertIs<ProbeOutcome.Unreachable>(outcome)
        assertEquals("connection refused", outcome.detail)
        assertFalse(outcome.detail.contains(TOKEN_FIXTURE))
        assertNull(transport.lastHeaders[AUTH_HEADER]?.contains(TOKEN_FIXTURE)?.let { if (it) "" else null })
    }
}