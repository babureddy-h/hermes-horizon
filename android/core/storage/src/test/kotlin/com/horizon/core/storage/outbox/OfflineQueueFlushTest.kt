package com.horizon.core.storage.outbox

import com.horizon.core.network.GatewayMessagePoster
import com.horizon.core.network.PostTransport
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.IOException
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

class OfflineQueueFlushTest {
    private val scope = CoroutineScope(SupervisorJob())
    private val store = InMemoryOutboxStore()

    @After
    fun cancelScope() {
        scope.cancel()
    }

    @Test
    fun stopsOnFailureAndRetriesTheSameIdempotencyKeyBeforeLaterInputs() =
        runBlocking {
            val attempts = mutableListOf<String>()
            var fail = true
            val queue =
                coordinator { _, headers, _ ->
                    val key = headers.getValue("Idempotency-Key")
                    attempts.add(key)
                    if (key == "second" && fail) 503 else 204
                }
            store.enqueue(input("first"))
            val second = store.enqueue(input("second"))
            store.enqueue(input("third"))

            assertEquals(FlushResult.Stopped(second, 503), queue.flush())
            assertEquals(listOf("first", "second"), attempts)
            assertEquals(listOf("second", "third"), queue.pendingItems().map { it.clientMsgId })
            assertEquals(false, queue.uiState.value.lastFlushSucceeded)

            fail = false
            assertEquals(FlushResult.Complete, queue.flush())
            assertEquals(listOf("first", "second", "second", "third"), attempts)
            assertEquals(OutboxUiState(0, false, true), queue.uiState.value)
        }

    @Test
    fun exceptionLeavesTheHeadAndRemainderQueued() =
        runBlocking {
            val head = store.enqueue(input("first"))
            store.enqueue(input("second"))
            val queue = coordinator { _, _, _ -> throw IOException() }

            assertEquals(FlushResult.Stopped(head, null), queue.flush())
            assertEquals(listOf("first", "second"), queue.pendingItems().map { it.clientMsgId })
        }

    @Test
    fun oneRecoveryUsesOneCollectorAndAttemptsDeliveryOnce() =
        runBlocking {
            val attempts = mutableListOf<String>()
            val queue =
                coordinator { _, headers, _ ->
                    attempts.add(headers.getValue("Idempotency-Key"))
                    503
                }
            store.enqueue(input("first"))
            val recoveries = MutableSharedFlow<Unit>()
            queue.start(recoveries)
            queue.start(recoveries)

            assertEquals(1, recoveries.subscriptionCount.value)
            recoveries.emit(Unit)
            withTimeout(5_000) { queue.uiState.first { it.lastFlushSucceeded == false } }
            assertEquals(listOf("first"), attempts)
        }

    @Test
    fun concurrentCallersShareTheSameFailedAttempt() =
        runBlocking {
            val entered = CountDownLatch(1)
            val release = CountDownLatch(1)
            val attempts = AtomicInteger()
            val queue =
                coordinator { _, _, _ ->
                    attempts.incrementAndGet()
                    entered.countDown()
                    check(release.await(5, TimeUnit.SECONDS))
                    503
                }
            val head = store.enqueue(input("first"))
            val first = async(start = CoroutineStart.UNDISPATCHED) { queue.flush() }
            try {
                assertTrue(entered.await(5, TimeUnit.SECONDS))
                assertTrue(queue.uiState.value.flushing)
                val second = async(start = CoroutineStart.UNDISPATCHED) { queue.flush() }
                release.countDown()
                assertEquals(FlushResult.Stopped(head, 503), first.await())
                assertEquals(first.await(), second.await())
                assertEquals(1, attempts.get())
                assertFalse(queue.uiState.value.flushing)
            } finally {
                release.countDown()
            }
        }

    private fun coordinator(transport: PostTransport): OfflineQueueCoordinator =
        OfflineQueueCoordinator(store, GatewayMessagePoster(transport) { "https://example.invalid" }, scope)
}
