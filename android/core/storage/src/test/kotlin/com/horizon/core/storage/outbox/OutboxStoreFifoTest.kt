package com.horizon.core.storage.outbox

import com.horizon.core.network.JsonString
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class OutboxStoreFifoTest {
    @Test
    fun preservesInsertionOrderAcrossConversations() {
        val store = InMemoryOutboxStore()
        val first = store.enqueue(input("first", conversation = "a", createdAt = 2))
        val second = store.enqueue(input("second", conversation = "b", createdAt = 1))
        val third = store.enqueue(input("third", conversation = "a", createdAt = 0))

        assertEquals(listOf(first, second, third), store.pendingItems().map { it.id })
        assertEquals(first, store.nextPending()?.id)
        assertEquals(3, store.countPending())
    }

    @Test
    fun deduplicatesQueuedAndSentInputs() {
        val store = InMemoryOutboxStore()
        val first = store.enqueue(input("first"))
        assertEquals(first, store.enqueue(input("first", conversation = "other")))
        assertEquals(1, store.countPending())

        store.markSent(first)
        assertEquals(first, store.enqueue(input("first")))
        assertEquals(0, store.countPending())
        assertNull(store.nextPending())
    }

    @Test
    fun markingSentKeepsOtherInputsInOrder() {
        val store = InMemoryOutboxStore()
        val first = store.enqueue(input("first"))
        val second = store.enqueue(input("second"))
        val third = store.enqueue(input("third"))

        store.markSent(second)

        assertEquals(listOf(first, third), store.pendingItems().map { it.id })
        assertEquals(2, store.countPending())
    }
}

internal fun input(
    msgId: String,
    conversation: String = "conversation",
    createdAt: Long = 0,
): OutboxRecord =
    OutboxRecord(
        clientMsgId = msgId,
        conversationId = conversation,
        kind = OutboxKind.TEXT_MESSAGE,
        payloadJson = JsonString.encode("ordinary input"),
        createdAtMillis = createdAt,
        state = OutboxState.QUEUED,
    )
