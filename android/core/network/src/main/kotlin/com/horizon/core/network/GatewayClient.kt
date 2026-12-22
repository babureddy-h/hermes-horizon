package com.horizon.core.network

import java.io.IOException
import java.net.ConnectException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import javax.net.ssl.SSLException

/** Result of contacting the gateway with the stored bearer token (S05 #13). */
sealed interface ProbeOutcome {
    /** The gateway accepted the token (HTTP 2xx). */
    data object Connected : ProbeOutcome

    /** The gateway rejected the token (HTTP 401 only): the app must lock out. */
    data object Unauthorized : ProbeOutcome

    /** The gateway answered with an unexpected status. */
    data class UnexpectedStatus(val statusCode: Int) : ProbeOutcome

    /** The gateway could not be reached at all. */
    data class Unreachable(
        val detail: String,
        val issue: ReachabilityIssue = ReachabilityIssue.UNKNOWN,
    ) : ProbeOutcome {
        // Preserve the original value identity. The issue is additive diagnostic metadata.
        override fun equals(other: Any?): Boolean = other is Unreachable && detail == other.detail

        override fun hashCode(): Int = detail.hashCode()

        override fun toString(): String = "Unreachable(issue=$issue)"
    }

    /** The session is locked out or unpaired: no request was sent. */
    data object TrafficHalted : ProbeOutcome
}

/** Sanitized transport failure types for connection testing (S07 #15, R-005). */
enum class ReachabilityIssue {
    DNS,
    CONNECTION_REFUSED,
    TIMEOUT,
    TLS,
    NETWORK,
    UNKNOWN,
}

/** Minimal HTTP abstraction so client logic is unit-testable without a network. */
fun interface HttpTransport {
    /**
     * Performs a GET and returns the HTTP status code. Throws [IOException] when
     * the host cannot be reached. Implementations must never log request headers.
     */
    fun get(
        url: String,
        headers: Map<String, String>,
    ): Int
}

/**
 * Sends authenticated requests to the Mac-side gateway (S05 #13).
 *
 * Every request carries `Authorization: Bearer <credential>`, built only by
 * [AuthHeaders]. The token is passed straight to the transport and is never stored
 * in a string that could be logged, exported or shown on screen.
 */
class GatewayClient(private val transport: HttpTransport) {
    /**
     * Setup-time probe of CANDIDATE credentials that are not in the vault yet, so the
     * token is passed explicitly. Steady-state calls must use [probePairedGateway].
     */
    fun probeHealth(
        baseUrl: String,
        token: String,
    ): ProbeOutcome = probe(baseUrl, mapOf(AuthHeaders.NAME to AuthHeaders.value(token)))

    /**
     * Steady-state authenticated probe. Sets no `Authorization` header itself: the
     * [AuthorizingTransport] choke point stamps the vault-backed bearer. Returns
     * [ProbeOutcome.TrafficHalted] when no bearer is available (no network I/O).
     */
    fun probePairedGateway(baseUrl: String): ProbeOutcome = probe(baseUrl, emptyMap())

    private fun probe(
        baseUrl: String,
        headers: Map<String, String>,
    ): ProbeOutcome {
        return try {
            classify(transport.get(baseUrl + HEALTH_PATH, headers))
        } catch (ignored: GatewayLockedException) {
            ProbeOutcome.TrafficHalted
        } catch (failure: IOException) {
            ProbeOutcome.Unreachable(NETWORK_ERROR_DETAIL, reachabilityIssue(failure))
        }
    }

    private fun reachabilityIssue(failure: IOException): ReachabilityIssue =
        when (failure) {
            is UnknownHostException -> ReachabilityIssue.DNS
            is ConnectException -> ReachabilityIssue.CONNECTION_REFUSED
            is SocketTimeoutException -> ReachabilityIssue.TIMEOUT
            is SSLException -> ReachabilityIssue.TLS
            else -> ReachabilityIssue.NETWORK
        }

    private fun classify(statusCode: Int): ProbeOutcome =
        when {
            statusCode >= MIN_SUCCESSFUL_STATUS && statusCode <= MAX_SUCCESSFUL_STATUS ->
                ProbeOutcome.Connected
            statusCode == UNAUTHORIZED_STATUS -> ProbeOutcome.Unauthorized
            else -> ProbeOutcome.UnexpectedStatus(statusCode)
        }

    private companion object {
        const val HEALTH_PATH = "/v1/health"
        const val NETWORK_ERROR_DETAIL = "Network error"
        const val UNAUTHORIZED_STATUS = 401
        const val MIN_SUCCESSFUL_STATUS = 200
        const val MAX_SUCCESSFUL_STATUS = 299
    }
}
