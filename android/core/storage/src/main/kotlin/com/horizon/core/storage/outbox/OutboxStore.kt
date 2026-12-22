package com.horizon.core.storage.outbox

/** Queueable inputs. There is no secret prompt kind by construction (Step 3.2:2 / Batch B002, R-007; S09-T5/R-015). */
enum class OutboxKind {
    TEXT_MESSAGE,
    FORM_ANSWER,
}

/** Delivery state of a stored input (Step 3.2:2 / Batch B002, R-007). */
enum class OutboxState {
    QUEUED,
    SENT,
}

/** Ordered input whose payload is excluded from diagnostics (Step 3.2:2 / Batch B002, R-007). */
data class OutboxRecord(
    val id: Long = 0L,
    val clientMsgId: String,
    val conversationId: String,
    val kind: OutboxKind,
    val payloadJson: String,
    val createdAtMillis: Long,
    val state: OutboxState,
) {
    override fun toString(): String = "OutboxRecord(id=$id, kind=$kind, state=$state)"
}

/** Synchronous FIFO persistence. Call from IO (Step 3.2:2 / Batch B002, R-007). */
interface OutboxStore {
    /** Inserts an input or returns its existing row id (Step 3.2:2 / Batch B002, R-007). */
    fun enqueue(record: OutboxRecord): Long

    /** Returns the oldest queued input (Step 3.2:2 / Batch B002, R-007). */
    fun nextPending(): OutboxRecord?

    /** Returns queued inputs in ascending row order (Step 3.2:2 / Batch B002, R-007). */
    fun pendingItems(): List<OutboxRecord>

    /** Marks the input delivered while retaining its idempotency key (Step 3.2:2 / Batch B002, R-007). */
    fun markSent(id: Long)

    /** Counts queued inputs (Step 3.2:2 / Batch B002, R-007). */
    fun countPending(): Int
}

/** Thread-safe FIFO test double (Step 3.2:2 / Batch B002, R-007). */
class InMemoryOutboxStore : OutboxStore {
    private val records = mutableListOf<OutboxRecord>()
    private var lastId = 0L

    @Synchronized
    override fun enqueue(record: OutboxRecord): Long {
        records.firstOrNull { it.clientMsgId == record.clientMsgId }?.let { return it.id }
        val id = ++lastId
        records.add(record.copy(id = id))
        return id
    }

    @Synchronized
    override fun nextPending(): OutboxRecord? = records.firstOrNull { it.state == OutboxState.QUEUED }

    @Synchronized
    override fun pendingItems(): List<OutboxRecord> = records.filter { it.state == OutboxState.QUEUED }

    @Synchronized
    override fun markSent(id: Long) {
        val index = records.indexOfFirst { it.id == id }
        if (index >= 0) records[index] = records[index].copy(state = OutboxState.SENT)
    }

    @Synchronized
    override fun countPending(): Int = records.count { it.state == OutboxState.QUEUED }
}
