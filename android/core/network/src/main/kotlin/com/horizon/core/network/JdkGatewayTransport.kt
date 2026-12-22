package com.horizon.core.network

import java.net.HttpURLConnection
import java.net.URL

/**
 * [HttpTransport] backed by [HttpURLConnection] — deliberately dependency-free so
 * the sandboxed build loop adds no new coordinates. Timeouts keep a dead gateway
 * from hanging the UI; unreachable is reported honestly and never retried
 * silently (automatic reconnect belongs to story S08, Batch B002 part 2).
 */
class JdkGatewayTransport(
    private val connectTimeoutMillis: Int = DEFAULT_CONNECT_TIMEOUT_MILLIS,
    private val readTimeoutMillis: Int = DEFAULT_READ_TIMEOUT_MILLIS,
) : HttpTransport {
    override fun get(
        url: String,
        headers: Map<String, String>,
    ): Int {
        val connection = URL(url).openConnection() as HttpURLConnection
        try {
            connection.requestMethod = REQUEST_METHOD_GET
            connection.connectTimeout = connectTimeoutMillis
            connection.readTimeout = readTimeoutMillis
            connection.instanceFollowRedirects = false
            headers.forEach { (name, value) -> connection.setRequestProperty(name, value) }
            return connection.responseCode
        } finally {
            connection.disconnect()
        }
    }

    private companion object {
        const val REQUEST_METHOD_GET = "GET"
        const val DEFAULT_CONNECT_TIMEOUT_MILLIS = 5000
        const val DEFAULT_READ_TIMEOUT_MILLIS = 5000
    }
}
