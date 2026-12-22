package com.horizon.core.network

/** Sends one POST without logging request data (Step 3.2:2 / Batch B002, R-007). */
fun interface PostTransport {
    /** Returns the HTTP status or propagates a transport failure (Step 3.2:2 / Batch B002, R-007). */
    fun post(
        url: String,
        headers: Map<String, String>,
        body: String,
    ): Int
}

/** Authenticates POST requests with the active bearer (Step 3.2:2 / Batch B002, R-007). */
class AuthorizingPostTransport(
    private val delegate: PostTransport,
    private val bearerProvider: BearerProvider,
    private val onUnauthorized: () -> Unit,
) : PostTransport {
    override fun post(
        url: String,
        headers: Map<String, String>,
        body: String,
    ): Int {
        val bearer = bearerProvider.bearerOrNull() ?: throw GatewayLockedException()
        val stamped =
            headers.filterKeys { !it.equals(AuthHeaders.NAME, ignoreCase = true) } +
                (AuthHeaders.NAME to AuthHeaders.value(bearer))
        val status = delegate.post(url, stamped, body)
        if (status == UNAUTHORIZED_STATUS) onUnauthorized()
        return status
    }

    private companion object {
        const val UNAUTHORIZED_STATUS = 401
    }
}
