package com.horizon.app.chat

import android.net.Uri
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.channels.trySendBlocking
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONException
import org.json.JSONObject
import java.io.IOException
import java.net.URL
import javax.net.ssl.HttpsURLConnection
import kotlin.coroutines.EmptyCoroutineContext

private const val REQUEST_TIMEOUT = 5000
private const val STREAM_IDLE_TIMEOUT = 45000
private const val UNAUTHORIZED = 401

private fun decodeObject(value: String): JSONObject =
    try {
        JSONObject(value)
    } catch (_: JSONException) {
        throw IOException("Malformed gateway response")
    }

internal class GatewayStatus(val code: Int) : IOException("Gateway returned HTTP $code")

internal sealed interface ChatStreamRecord {
    data object Connected : ChatStreamRecord

    data class Event(val cursor: String?, val data: JSONObject) : ChatStreamRecord
}

internal class ChatGateway(
    private val baseUrl: String,
    private val transport: GatewayConnection,
    private val bearer: () -> String?,
    private val unauthorized: (String, String?) -> Unit,
) {
    suspend fun request(
        path: String,
        method: String = "GET",
        body: JSONObject? = null,
        key: String? = null,
    ): JSONObject =
        withContext(Dispatchers.IO) {
            val token = bearer() ?: throw IOException("Session unavailable")
            val connection = open(path, token, method, REQUEST_TIMEOUT)
            try {
                key?.let { connection.setRequestProperty("Idempotency-Key", it) }
                if (body != null) {
                    val bytes = body.toString().toByteArray()
                    try {
                        connection.doOutput = true
                        connection.setRequestProperty("Content-Type", "application/json")
                        connection.setFixedLengthStreamingMode(bytes.size)
                        connection.outputStream.use { it.write(bytes) }
                    } finally {
                        bytes.fill(0)
                    }
                }
                checkStatus(connection, token)
                val response = connection.inputStream.bufferedReader().use { it.readText() }
                if (response.isBlank()) JSONObject() else decodeObject(response)
            } finally {
                connection.disconnect()
            }
        }

    fun events(
        cid: String,
        cursor: String?,
    ) = callbackFlow {
        val token = bearer() ?: throw IOException("Session unavailable")
        val query = cursor?.let { "?after=${Uri.encode(it)}" }.orEmpty()
        val connection = open("${conversationPath(cid)}/events$query", token, "GET", STREAM_IDLE_TIMEOUT)
        val reader =
            launch(Dispatchers.IO) {
                try {
                    connection.setRequestProperty("Accept", "text/event-stream")
                    checkStatus(connection, token)
                    trySendBlocking(ChatStreamRecord.Connected)
                    connection.inputStream.bufferedReader().use { input ->
                        var id: String? = null
                        val data = mutableListOf<String>()
                        for (line in input.lineSequence()) {
                            when {
                                line.isEmpty() -> {
                                    if (data.isNotEmpty()) {
                                        val record = ChatStreamRecord.Event(id, decodeObject(data.joinToString("\n")))
                                        if (trySendBlocking(record).isFailure) break
                                    }
                                    id = null
                                    data.clear()
                                }
                                line.startsWith("id:") -> id = line.removePrefix("id:").trim()
                                line.startsWith("data:") -> data.add(line.removePrefix("data:").removePrefix(" "))
                            }
                        }
                    }
                    // A revoked stream closes without an HTTP status. Recheck the token
                    // before normal reconnect backoff so lockout can surface immediately.
                    request("/v1/identity/me")
                    close(IOException("Event stream closed"))
                } catch (error: IOException) {
                    close(error)
                } finally {
                    connection.disconnect()
                }
            }
        awaitClose {
            reader.cancel()
            Dispatchers.IO.dispatch(EmptyCoroutineContext) { connection.disconnect() }
        }
    }

    private fun open(
        path: String,
        token: String,
        method: String,
        timeout: Int,
    ): HttpsURLConnection =
        transport.open(URL(baseUrl + path)).apply {
            requestMethod = method
            instanceFollowRedirects = false
            connectTimeout = REQUEST_TIMEOUT
            readTimeout = timeout
            setRequestProperty("Authorization", "Bearer $token")
        }

    private fun checkStatus(
        connection: HttpsURLConnection,
        token: String,
    ) {
        val status = connection.responseCode
        if (status == UNAUTHORIZED) unauthorized(token, accessRejectionCode(connection))
        if (status !in HttpsURLConnection.HTTP_OK until HttpsURLConnection.HTTP_MULT_CHOICE) throw GatewayStatus(status)
    }
}

internal fun conversationPath(cid: String): String = "/v1/conversations/${Uri.encode(cid)}"

internal fun accessRejectionCode(connection: java.net.HttpURLConnection): String? =
    runCatching {
        connection.errorStream?.bufferedReader()?.use {
            JSONObject(it.readText()).optJSONObject("detail")?.optString("code")
        }
    }.getOrNull()
