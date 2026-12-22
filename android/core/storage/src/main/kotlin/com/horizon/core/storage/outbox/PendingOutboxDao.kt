package com.horizon.core.storage.outbox

import androidx.room.ColumnInfo
import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.Index
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.PrimaryKey
import androidx.room.Query
import androidx.room.RoomDatabase
import androidx.room.Transaction

@Entity(
    tableName = "pending_outbox",
    indices = [Index(value = ["client_msg_id"], unique = true), Index(value = ["state", "id"])],
)
@Suppress("LongParameterList")
internal class PendingOutboxEntity(
    @PrimaryKey(autoGenerate = true) val id: Long,
    @ColumnInfo(name = "client_msg_id") val clientMsgId: String,
    @ColumnInfo(name = "conversation_id") val conversationId: String,
    val kind: OutboxKind,
    @ColumnInfo(name = "payload_json") val payloadJson: String,
    @ColumnInfo(name = "created_at_millis") val createdAtMillis: Long,
    val state: OutboxState,
) {
    fun toRecord(): OutboxRecord =
        OutboxRecord(
            id = id,
            clientMsgId = clientMsgId,
            conversationId = conversationId,
            kind = kind,
            payloadJson = payloadJson,
            createdAtMillis = createdAtMillis,
            state = state,
        )
}

@Dao
internal abstract class PendingOutboxDao {
    @Insert(onConflict = OnConflictStrategy.IGNORE)
    abstract fun insert(entity: PendingOutboxEntity): Long

    @Query("SELECT id FROM pending_outbox WHERE client_msg_id = :clientMsgId")
    abstract fun findId(clientMsgId: String): Long

    @Transaction
    open fun enqueue(entity: PendingOutboxEntity): Long {
        val inserted = insert(entity)
        return if (inserted == -1L) findId(entity.clientMsgId) else inserted
    }

    @Query("SELECT * FROM pending_outbox WHERE state = 'QUEUED' ORDER BY id ASC LIMIT 1")
    abstract fun nextPending(): PendingOutboxEntity?

    @Query("SELECT * FROM pending_outbox WHERE state = 'QUEUED' ORDER BY id ASC")
    abstract fun pendingItems(): List<PendingOutboxEntity>

    @Query("UPDATE pending_outbox SET state = 'SENT' WHERE id = :id")
    abstract fun markSent(id: Long)

    @Query("SELECT COUNT(*) FROM pending_outbox WHERE state = 'QUEUED'")
    abstract fun countPending(): Int
}

@Database(entities = [PendingOutboxEntity::class], version = 1, exportSchema = false)
internal abstract class PendingOutboxDatabase : RoomDatabase() {
    abstract fun outbox(): PendingOutboxDao
}
