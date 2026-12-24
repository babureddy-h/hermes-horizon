package com.horizon.core.network

import java.net.HttpURLConnection
import java.net.URL

/**
 * [HttpTransport] backed by [HttpURLConnection] — deliberately dependency-free so
 * the sandboxed build loop adds no new coordinates. Timeouts keep a dead gateway
 * from hanging the UI. Each call makes one request. [ConnectionMonitor] handles
 * automatic reconnect (S08 #16, R-006).
 */
class JdkGatewayTransport(
    private val connectTimeoutMillis: Int = DEFAULT_CONNECT_TIMEOUT_MILLIS,
    private val readTimeoutMillis: Int = DEFAULT_READ_TIMEOUT_MILLIS,
    private val openConnection: (URL) -> HttpURLConnection = { it.openConnection() as HttpURLConnection },
    private val onUnauthorized: (HttpURLConnection, Map<String, String>) -> Unit = { _, _ -> },
) : HttpTransport, PostTransport {
    override fun get(
        url: String,
        headers: Map<String, String>,
    ): Int = request(url, headers, "GET")

    override fun post(
        url: String,
        headers: Map<String, String>,
        body: String,
    ): Int = request(url, headers, "POST", body)

    private fun request(
        url: String,
        headers: Map<String, String>,
        method: String,
        body: String? = null,
    ): Int {
        val connection = openConnection(URL(url))
        try {
            connection.requestMethod = method
            connection.connectTimeout = connectTimeoutMillis
            connection.readTimeout = readTimeoutMillis
            connection.instanceFollowRedirects = false
            headers.forEach { (name, value) -> connection.setRequestProperty(name, value) }
            if (body != null) {
                val bytes = body.toByteArray(Charsets.UTF_8)
                connection.doOutput = true
                connection.setFixedLengthStreamingMode(bytes.size)
                connection.outputStream.use { it.write(bytes) }
            }
            val status = connection.responseCode
            if (status == HttpURLConnection.HTTP_UNAUTHORIZED) onUnauthorized(connection, headers)
            return status
        } finally {
            connection.disconnect()
        }
    }

    private companion object {
        const val DEFAULT_CONNECT_TIMEOUT_MILLIS = 5000
        const val DEFAULT_READ_TIMEOUT_MILLIS = 5000
    }
}
