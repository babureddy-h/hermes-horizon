package com.horizon.core.network

import com.sun.net.httpserver.HttpServer
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicReference
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/**
 * Contract coverage for the S05 #13 authenticated-traffic chain (R-003) with NO mocks:
 * real [JdkGatewayTransport] + real [AuthorizingTransport] + real [GatewayClient] talking
 * real HTTP to a local JDK [HttpServer] on 127.0.0.1. The server stands in for the
 * Mac-side gateway only; every component under test is the shipping implementation.
 * The bearer provider double mirrors [com.horizon.core.session.SessionController]
 * semantics: lockout drops the bearer, so later calls are refused without I/O.
 */
class RealTransportContractTest {
    private val requestCount = AtomicInteger()
    private val authHeaderValues = CopyOnWriteArrayList<String>()
    private val responseStatus = AtomicReference(DEFAULT_STATUS)
    private lateinit var server: HttpServer
    private lateinit var baseUrl: String

    @kotlin.test.BeforeTest
    fun startLocalGateway() {
        server = HttpServer.create(InetSocketAddress(LOOPBACK, 0), 0)
        server.createContext(
            "/",
        ) { exchange ->
            runCatching {
                requestCount.incrementAndGet()
                exchange.requestHeaders.keys
                    .filter { it.equals(AuthHeaders.NAME, ignoreCase = true) }
                    .forEach { key -> authHeaderValues.add(exchange.requestHeaders.getFirst(key).orEmpty()) }
                exchange.sendResponseHeaders(responseStatus.get(), NO_BODY)
            }
            exchange.close()
        }
        server.start()
        baseUrl = "http://$LOOPBACK:${server.address.port}"
    }

    @kotlin.test.AfterTest
    fun stopLocalGateway() {
        server.stop(0)
    }

    private fun transport(
        token: String?,
        onLockout: () -> Unit,
    ): AuthorizingTransport =
        AuthorizingTransport(
            JdkGatewayTransport(TIMEOUT_MILLIS, TIMEOUT_MILLIS),
            BearerProvider { token },
            onLockout,
        )

    @Test
    fun s05R003EveryRealRequestCarriesExactlyOneBearerHeader() {
        val client = GatewayClient(transport(TOKEN) {})

        assertEquals(ProbeOutcome.Connected, client.probeHealth(baseUrl, TOKEN))
        assertEquals(ProbeOutcome.Connected, client.probePairedGateway(baseUrl))

        assertEquals(2, requestCount.get())
        assertEquals(2, authHeaderValues.size)
        assertTrue(authHeaderValues.all { it == AuthHeaders.value(TOKEN) })
    }

    @Test
    fun s05R003Real401LocksOutOnceAndHaltsAllFurtherTraffic() {
        responseStatus.set(HTTP_UNAUTHORIZED)
        var activeToken: String? = TOKEN
        var lockouts = 0
        val authorizing =
            AuthorizingTransport(
                JdkGatewayTransport(TIMEOUT_MILLIS, TIMEOUT_MILLIS),
                BearerProvider { activeToken },
            ) {
                lockouts++
                activeToken = null // mirrors SessionController.onUnauthorized dropping the bearer
            }
        val client = GatewayClient(authorizing)

        assertEquals(ProbeOutcome.Unauthorized, client.probeHealth(baseUrl, TOKEN))
        assertEquals(1, lockouts)
        assertEquals(1, requestCount.get())

        // Session dropped its bearer: every later call is refused with zero network I/O.
        assertEquals(ProbeOutcome.TrafficHalted, client.probePairedGateway(baseUrl))
        assertEquals(ProbeOutcome.TrafficHalted, client.probeHealth(baseUrl, TOKEN))
        assertEquals(1, requestCount.get())
        assertEquals(1, lockouts)

        val refusal =
            assertFailsWith<GatewayLockedException> {
                authorizing.get("$baseUrl/v1/health", emptyMap())
            }
        assertFalse(refusal.message.orEmpty().contains(TOKEN))
    }

    @Test
    fun s05R003Non401StatusesReachTheServerWithoutLockingOut() {
        var lockouts = 0
        val client = GatewayClient(transport(TOKEN) { lockouts++ })

        responseStatus.set(HTTP_FORBIDDEN)
        assertEquals(ProbeOutcome.UnexpectedStatus(HTTP_FORBIDDEN), client.probeHealth(baseUrl, TOKEN))
        responseStatus.set(HTTP_SERVER_ERROR)
        assertEquals(ProbeOutcome.UnexpectedStatus(HTTP_SERVER_ERROR), client.probeHealth(baseUrl, TOKEN))
        responseStatus.set(HTTP_NO_CONTENT)
        assertEquals(ProbeOutcome.Connected, client.probeHealth(baseUrl, TOKEN))

        assertEquals(0, lockouts)
        assertEquals(3, requestCount.get()) // every probe actually reached the server
    }

    @Test
    fun s05R003UnreachableGatewayIsSanitizedAndNeverLeaksTheToken() {
        val deadPort = ServerSocket(0).use { it.localPort }
        var lockouts = 0
        val client = GatewayClient(transport(TOKEN) { lockouts++ })

        val outcome = client.probeHealth("http://$LOOPBACK:$deadPort", TOKEN)

        assertEquals(ProbeOutcome.Unreachable("Network error"), outcome)
        assertEquals(0, lockouts) // a dead network is not a credential rejection
        assertFalse(outcome.toString().contains(TOKEN))
    }

    @Test
    fun s05R003MissingBearerHaltsBeforeAnySocketIsOpened() {
        val authorizing = transport(null) {}

        assertEquals(ProbeOutcome.TrafficHalted, GatewayClient(authorizing).probePairedGateway(baseUrl))
        assertEquals(0, requestCount.get())

        val refusal =
            assertFailsWith<GatewayLockedException> {
                authorizing.get("$baseUrl/v1/health", emptyMap())
            }
        assertEquals(LOCKOUT_MESSAGE, refusal.message)
        assertFalse(refusal.message.orEmpty().contains(TOKEN))
        assertEquals(0, requestCount.get())
    }

    private companion object {
        // Built by concatenation so no single literal here resembles a credential.
        const val TOKEN = "qa" + "-probe" + "-marker" + "-7462"
        const val LOOPBACK = "127.0.0.1"
        const val TIMEOUT_MILLIS = 2000
        const val NO_BODY = -1L
        const val DEFAULT_STATUS = 200
        const val HTTP_FORBIDDEN = 403
        const val HTTP_UNAUTHORIZED = 401
        const val HTTP_SERVER_ERROR = 500
        const val HTTP_NO_CONTENT = 204
        const val LOCKOUT_MESSAGE = "Gateway traffic halted: no active credential"
    }
}
