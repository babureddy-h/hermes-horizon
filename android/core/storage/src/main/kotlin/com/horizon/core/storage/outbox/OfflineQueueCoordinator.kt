package com.horizon.core.storage.outbox

import com.horizon.core.network.GatewayMessagePoster
import com.horizon.core.network.JsonString
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.Instant
import java.util.UUID

/** Observable queue state for the sent-later badge (Step 3.2:2 / Batch B002, R-007). */
data class OutboxUiState(
    val pendingCount: Int = 0,
    val flushing: Boolean = false,
    val lastFlushSucceeded: Boolean? = null,
)

/** Sanitized result of a flush attempt (Step 3.2:2 / Batch B002, R-007). */
sealed interface FlushResult {
    /** All inputs in the snapshot were sent (Step 3.2:2 / Batch B002, R-007). */
    data object Complete : FlushResult

    /** Delivery stopped at this row, if known (Step 3.2:2 / Batch B002, R-007). */
    data class Stopped(val rowId: Long?, val httpStatus: Int?) : FlushResult
}

/** Owns FIFO delivery and exposes queued inputs (Step 3.2:2 / Batch B002, R-007). */
class OfflineQueueCoordinator(
    private val store: OutboxStore,
    private val poster: GatewayMessagePoster,
    private val scope: CoroutineScope,
) {
    private val lock = Any()
    private val mutableState = MutableStateFlow(OutboxUiState())
    private var recoveryJob: Job? = null
    private var inFlight: CompletableDeferred<FlushResult>? = null

    /** State for the sent-later badge (Step 3.2:2 / Batch B002, R-007). */
    val uiState: StateFlow<OutboxUiState> = mutableState.asStateFlow()

    init {
        scope.launch(Dispatchers.IO) {
            synchronized(lock) {
                runCatching { refreshCount() }
            }
        }
    }

    /** Subscribes once to reconnects (Step 3.2:2 / Batch B002, R-007). */
    @Synchronized
    fun start(recoveries: SharedFlow<Unit>) {
        if (recoveryJob?.isCompleted == false) return
        recoveryJob = scope.launch(start = CoroutineStart.UNDISPATCHED) { recoveries.collect { flush() } }
    }

    /** Persists ordinary chat text on the caller's IO thread (Step 3.2:2 / Batch B002, R-007; S09-T5/R-015). */
    fun enqueueText(
        conversationId: String,
        text: String,
    ): Long =
        synchronized(lock) {
            store.enqueue(
                OutboxRecord(
                    clientMsgId = UUID.randomUUID().toString(),
                    conversationId = conversationId,
                    kind = OutboxKind.TEXT_MESSAGE,
                    payloadJson = JsonString.encode(text),
                    createdAtMillis = System.currentTimeMillis(),
                    state = OutboxState.QUEUED,
                ),
            ).also { refreshCount() }
        }

    /** Reads the queued snapshot on the caller's IO thread (Step 3.2:2 / Batch B002, R-007). */
    fun pendingItems(): List<OutboxRecord> = store.pendingItems()

    /** Flush before any history sync (Step 3.2:2 / Batch B002, R-007; S09-T3). */
    @OptIn(ExperimentalCoroutinesApi::class)
    suspend fun flush(): FlushResult {
        val flight =
            synchronized(lock) {
                inFlight ?: CompletableDeferred<FlushResult>().also {
                    inFlight = it
                    mutableState.value = mutableState.value.copy(flushing = true)
                    scope.launch(Dispatchers.IO, start = CoroutineStart.ATOMIC) { finishFlush(it) }
                }
            }
        return flight.await()
    }

    private suspend fun finishFlush(flight: CompletableDeferred<FlushResult>) {
        var result: FlushResult? = null
        try {
            result = withContext(Dispatchers.IO) { deliverPending() }
        } finally {
            synchronized(lock) {
                inFlight = null
                mutableState.value =
                    mutableState.value.copy(flushing = false, lastFlushSucceeded = result == FlushResult.Complete)
                if (result == null) flight.cancel() else flight.complete(result)
            }
        }
    }

    @Suppress("TooGenericExceptionCaught", "SwallowedException")
    private suspend fun deliverPending(): FlushResult {
        var rowId: Long? = null
        return try {
            for (record in store.pendingItems()) {
                currentCoroutineContext().ensureActive()
                rowId = record.id
                val status =
                    poster.postMessage(
                        record.conversationId,
                        record.clientMsgId,
                        JsonString.decode(record.payloadJson),
                        Instant.ofEpochMilli(record.createdAtMillis).toString(),
                    )
                if (status !in SUCCESSFUL_STATUS) return FlushResult.Stopped(rowId, status)
                synchronized(lock) {
                    store.markSent(record.id)
                    refreshCount()
                }
            }
            FlushResult.Complete
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (ignored: Exception) {
            FlushResult.Stopped(rowId, null)
        }
    }

    private fun refreshCount() {
        mutableState.value = mutableState.value.copy(pendingCount = store.countPending())
    }

    private companion object {
        val SUCCESSFUL_STATUS = 200..299
    }
}
