package com.horizon.core.network

import java.io.IOException
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertIs

private const val FIXTURE = "fixture-credential-0001"
private const val ADVERSARIAL = "Bearer attacker-supplied-value"
private const val AUTH = "Authorization"
private const val BASE = "https://mac.local:8642"
private const val STATUS_OK = 200
private const val STATUS_UNAUTHORIZED = 401
private const val STATUS_FORBIDDEN = 403
private const val STATUS_SERVER_ERROR = 500

class AuthorizingTransportTest {
    private class FakeTransport(
        private val status: Int = STATUS_OK,
        private val failure: IOException? = null,
    ) : HttpTransport {
        var calls = 0
        val seenHeaders = mutableListOf<Map<String, String>>()

        override fun get(
            url: String,
            headers: Map<String, String>,
        ): Int {
            calls++
            seenHeaders += headers
            failure?.let { throw it }
            return status
        }
    }

    private class Harness(
        val delegate: FakeTransport,
        var token: String? = FIXTURE,
        onUnauthorized: Harness.() -> Unit = {},
    ) {
        var lockouts = 0
        val transport =
            AuthorizingTransport(delegate, { token }) {
                lockouts++
                onUnauthorized()
            }
    }

    @Test
    fun stampsProviderTokenAndReplacesAdversarialHeaders() {
        val h = Harness(FakeTransport())
        h.transport.get(BASE, mapOf(AUTH to ADVERSARIAL, "authorization" to "", "X-Keep" to "1"))
        h.transport.get(BASE, mapOf(AUTH to ""))
        h.transport.get(BASE, emptyMap())
        assertEquals(3, h.delegate.calls)
        h.delegate.seenHeaders.forEach {
            assertEquals("Bearer $FIXTURE", it[AUTH])
            assertEquals(1, it.keys.count { key -> key.equals(AUTH, ignoreCase = true) })
        }
        assertEquals("1", h.delegate.seenHeaders.first()["X-Keep"])
    }

    @Test
    fun nullBearerThrowsLockedWithoutTouchingDelegate() {
        val h = Harness(FakeTransport(), token = null)
        val error = assertFailsWith<GatewayLockedException> { h.transport.get(BASE, emptyMap()) }
        assertEquals(0, h.delegate.calls)
        assertEquals(0, h.lockouts)
        assertFalse(error.message.orEmpty().contains(FIXTURE))
    }

    @Test
    fun unauthorizedLocksOutOnceAndHaltsAllTraffic() {
        val h = Harness(FakeTransport(status = STATUS_UNAUTHORIZED)) { token = null }
        assertEquals(STATUS_UNAUTHORIZED, h.transport.get(BASE, emptyMap()))
        assertEquals(1, h.lockouts)
        assertFailsWith<GatewayLockedException> { h.transport.get(BASE, emptyMap()) }
        assertEquals(1, h.delegate.calls)
        assertEquals(1, h.lockouts)
    }

    @Test
    fun otherFailuresDoNotLockOut() {
        listOf(STATUS_FORBIDDEN, STATUS_SERVER_ERROR, STATUS_OK).forEach { status ->
            val h = Harness(FakeTransport(status = status))
            assertEquals(status, h.transport.get(BASE, emptyMap()))
            assertEquals(0, h.lockouts)
        }
        val io = Harness(FakeTransport(failure = IOException("connection refused")))
        assertFailsWith<IOException> { io.transport.get(BASE, emptyMap()) }
        assertEquals(0, io.lockouts)
    }

    @Test
    fun pairedProbeMapsOutcomesWithoutLeakingTheToken() {
        fun outcome(h: Harness) = GatewayClient(h.transport).probePairedGateway(BASE)

        val ok = Harness(FakeTransport())
        assertIs<ProbeOutcome.Connected>(outcome(ok))
        assertEquals("Bearer $FIXTURE", ok.delegate.seenHeaders.single()[AUTH])
        assertEquals(0, ok.lockouts)

        assertIs<ProbeOutcome.Unauthorized>(outcome(Harness(FakeTransport(status = STATUS_UNAUTHORIZED))))
        val forbidden = outcome(Harness(FakeTransport(status = STATUS_FORBIDDEN)))
        assertEquals(ProbeOutcome.UnexpectedStatus(STATUS_FORBIDDEN), forbidden)
        val server = Harness(FakeTransport(status = STATUS_SERVER_ERROR))
        assertEquals(ProbeOutcome.UnexpectedStatus(STATUS_SERVER_ERROR), outcome(server))
        assertEquals(0, server.lockouts)

        val io = Harness(FakeTransport(failure = IOException("connection refused for $FIXTURE")))
        val unreachable = outcome(io)
        assertIs<ProbeOutcome.Unreachable>(unreachable)
        assertFalse(unreachable.detail.contains(FIXTURE))
        assertEquals(0, io.lockouts)

        val locked = Harness(FakeTransport(), token = null)
        assertEquals(ProbeOutcome.TrafficHalted, outcome(locked))
        assertEquals(0, locked.delegate.calls)

        listOf(forbidden, server.let { outcome(it) }, unreachable, ProbeOutcome.TrafficHalted).forEach {
            assertFalse(it.toString().contains(FIXTURE))
        }
    }
}
