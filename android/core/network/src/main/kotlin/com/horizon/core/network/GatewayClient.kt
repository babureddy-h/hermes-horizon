package com.horizon.core.network

import java.io.IOException

/** Result of contacting the gateway with the stored bearer token (S05 #13). */
sealed interface ProbeOutcome {
    /** The gateway accepted the token (HTTP 2xx). */
    data object Connected : ProbeOutcome

    /** The gateway rejected the token (HTTP 401/403): the app must lock out. */
    data object Unauthorized : ProbeOutcome

    /** The gateway answered with an unexpected status. */
    data class UnexpectedStatus(val statusCode: Int) : ProbeOutcome

    /** The gateway could not be reached at all. */
    data class Unreachable(val detail: String) : ProbeOutcome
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
 * Every request carries `Authorization: Bearer <credential>`. The token is passed
 * straight to the transport and is never stored in a string that could be
 * logged, exported or shown on screen.
 */
class GatewayClient(private val transport: HttpTransport) {
    fun probeHealth(
        baseUrl: String,
        token: String,
    ): ProbeOutcome {
        val url = baseUrl + HEALTH_PATH
        val headers = mapOf(AUTHORIZATION_HEADER to bearerHeaderValue(token))
        val statusCode =
            try {
                transport.get(url, headers)
            } catch (exception: IOException) {
                return ProbeOutcome.Unreachable(exception.message ?: NETWORK_ERROR_DETAIL)
            }
        return when {
            statusCode >= MIN_SUCCESSFUL_STATUS && statusCode <= MAX_SUCCESSFUL_STATUS ->
                ProbeOutcome.Connected
            statusCode == UNAUTHORIZED_STATUS || statusCode == FORBIDDEN_STATUS ->
                ProbeOutcome.Unauthorized
            else -> ProbeOutcome.UnexpectedStatus(statusCode)
        }
    }

    internal fun bearerHeaderValue(token: String): String = "$BEARER_PREFIX$token"

    private companion object {
        const val HEALTH_PATH = "/v1/health"
        const val AUTHORIZATION_HEADER = "Authorization"
        const val BEARER_PREFIX = "Bearer "
        const val NETWORK_ERROR_DETAIL = "Network error"
        const val UNAUTHORIZED_STATUS = 401
        const val FORBIDDEN_STATUS = 403
        const val MIN_SUCCESSFUL_STATUS = 200
        const val MAX_SUCCESSFUL_STATUS = 299
    }
}
