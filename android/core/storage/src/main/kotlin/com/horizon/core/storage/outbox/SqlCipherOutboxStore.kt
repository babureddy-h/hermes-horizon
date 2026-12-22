package com.horizon.core.storage.outbox

import android.content.Context
import androidx.room.Room
import com.horizon.core.storage.SecretCipher
import com.horizon.core.storage.writeSealedBlob
import net.zetetic.database.sqlcipher.SupportOpenHelperFactory
import java.io.File
import java.security.SecureRandom
import java.util.Base64

/** Room outbox opened only through SQLCipher (Step 3.2:2 / Batch B002, R-007). */
class SqlCipherOutboxStore(
    context: Context,
    cipher: SecretCipher,
    dbName: String = "horizon_outbox.db",
) : OutboxStore {
    private val appContext = context.applicationContext

    private val dao by lazy {
        System.loadLibrary("sqlcipher")
        val passphrase = loadOrCreatePassphrase(appContext, cipher, dbName)
        Room.databaseBuilder(appContext, PendingOutboxDatabase::class.java, dbName)
            .openHelperFactory(SupportOpenHelperFactory(passphrase))
            .build()
            .outbox()
    }

    override fun enqueue(record: OutboxRecord): Long =
        dao.enqueue(
            PendingOutboxEntity(
                id = 0L,
                clientMsgId = record.clientMsgId,
                conversationId = record.conversationId,
                kind = record.kind,
                payloadJson = record.payloadJson,
                createdAtMillis = record.createdAtMillis,
                state = record.state,
            ),
        )

    override fun nextPending(): OutboxRecord? = dao.nextPending()?.toRecord()

    override fun pendingItems(): List<OutboxRecord> = dao.pendingItems().map(PendingOutboxEntity::toRecord)

    override fun markSent(id: Long) = dao.markSent(id)

    override fun countPending(): Int = dao.countPending()

    private companion object {
        const val KEY_BLOB_NAME = "horizon_outbox.key.blob"
        const val PASSPHRASE_SIZE = 32

        @Synchronized
        fun loadOrCreatePassphrase(
            context: Context,
            cipher: SecretCipher,
            dbName: String,
        ): ByteArray {
            val blob = File(context.filesDir, KEY_BLOB_NAME)
            if (blob.exists()) {
                val encoded = cipher.decrypt(blob.readBytes())
                return try {
                    Base64.getDecoder().decode(encoded).also { check(it.size == PASSPHRASE_SIZE) }
                } finally {
                    encoded.fill(0)
                }
            }
            check(!context.getDatabasePath(dbName).exists()) { "Outbox key blob missing" }
            val passphrase = ByteArray(PASSPHRASE_SIZE).also(SecureRandom()::nextBytes)
            val encoded = Base64.getEncoder().encode(passphrase)
            try {
                writeSealedBlob(blob, cipher, encoded)
            } finally {
                encoded.fill(0)
            }
            return passphrase
        }
    }
}
