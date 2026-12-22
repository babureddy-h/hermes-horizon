package com.horizon.core.network

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Test

class GatewayMessagePosterTest {
    @Test
    fun sendsEscapedJsonAndAnIdempotencyKey() {
        val transport =
            PostTransport { url, headers, body ->
                assertEquals("https://example.invalid/v1/conversations/a%2Fb%20c/messages", url)
                assertEquals("message-1", headers["Idempotency-Key"])
                assertEquals("application/json", headers["Content-Type"])
                assertEquals(
                    """{"clientMsgId":"message-1","text":"a\"b\u000ac\\d","queuedAt":"1970-01-01T00:00:00Z"}""",
                    body,
                )
                204
            }
        val poster = GatewayMessagePoster(transport) { "https://example.invalid/" }

        assertEquals(204, poster.postMessage("a/b c", "message-1", "a\"b\nc\\d", "1970-01-01T00:00:00Z"))
    }

    @Test
    fun lockedPostStopsBeforeTransport() {
        var transmitted = false
        val transport =
            AuthorizingPostTransport(
                delegate = { _, _, _ ->
                    transmitted = true
                    204
                },
                bearerProvider = { null },
                onUnauthorized = { error("No HTTP response expected") },
            )

        assertThrows(GatewayLockedException::class.java) {
            transport.post("https://example.invalid", emptyMap(), "{}")
        }
        assertFalse(transmitted)
    }
}
