package com.horizon.core.network

/** Supplies the current session bearer, or null when the app holds none (locked out / unpaired). */
fun interface BearerProvider {
    fun bearerOrNull(): String?
}

/**
 * Thrown, without any network I/O, when a gateway call is attempted while no bearer is
 * available. The message never contains token material.
 */
class GatewayLockedException : Exception("Gateway traffic halted: no active credential")

/** The only place the `Authorization` header name and value are constructed. */
internal object AuthHeaders {
    const val NAME = "Authorization"
    private const val BEARER_PREFIX = "Bearer "

    fun value(token: String): String = "$BEARER_PREFIX$token"
}

/**
 * Single choke point for authenticated gateway traffic (S05 #13, R-003).
 *
 * Any caller-supplied `Authorization` header is discarded and replaced with
 * `Bearer <provider token>`. When the provider has no token the call fails with
 * [GatewayLockedException] and [delegate] is never touched. An HTTP 401 invokes
 * [onUnauthorized] once for that response; since the session then drops its bearer,
 * every later call is refused with zero network I/O until re-pairing succeeds.
 * Every other status (and I/O failure) passes through untouched.
 */
class AuthorizingTransport(
    private val delegate: HttpTransport,
    private val bearerProvider: BearerProvider,
    private val onUnauthorized: () -> Unit,
) : HttpTransport {
    override fun get(
        url: String,
        headers: Map<String, String>,
    ): Int {
        val bearer = bearerProvider.bearerOrNull() ?: throw GatewayLockedException()
        val stamped =
            headers.filterKeys { !it.equals(AuthHeaders.NAME, ignoreCase = true) } +
                (AuthHeaders.NAME to AuthHeaders.value(bearer))
        val status = delegate.get(url, stamped)
        if (status == UNAUTHORIZED_STATUS) onUnauthorized()
        return status
    }

    private companion object {
        const val UNAUTHORIZED_STATUS = 401
    }
}
