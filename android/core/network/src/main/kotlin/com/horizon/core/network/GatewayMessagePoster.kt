package com.horizon.core.network

import java.net.URLEncoder

/** Posts queued inputs via the authenticated transport (Step 3.2:2 / Batch B002, R-007). */
class GatewayMessagePoster(
    private val transport: PostTransport,
    private val baseUrl: () -> String,
) {
    /** Sends one input with its original idempotency key (Step 3.2:2 / Batch B002, R-007). */
    fun postMessage(
        conversationId: String,
        clientMsgId: String,
        text: String,
        queuedAtIso: String,
    ): Int {
        require(conversationId.isNotEmpty() && conversationId != "." && conversationId != "..")
        val segment = URLEncoder.encode(conversationId, Charsets.UTF_8.name()).replace("+", "%20")
        val headers = mapOf("Idempotency-Key" to clientMsgId, "Content-Type" to "application/json")
        val body =
            """{"clientMsgId":${JsonString.encode(clientMsgId)},"text":${JsonString.encode(text)},""" +
                """"queuedAt":${JsonString.encode(queuedAtIso)}}"""
        return transport.post("${baseUrl().trimEnd('/')}/v1/conversations/$segment/messages", headers, body)
    }
}
