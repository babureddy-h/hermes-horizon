package com.horizon.app.chat

import android.content.Context
import android.util.AtomicFile
import com.horizon.core.storage.AndroidKeystoreCipher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.security.MessageDigest

internal fun JSONObject.string(key: String): String = opt(key) as? String ?: ""

internal fun JSONArray?.objects(): List<JSONObject> =
    if (this == null) emptyList() else List(length()) { optJSONObject(it) }.filterNotNull()

internal fun json(vararg values: Pair<String, Any?>): JSONObject =
    JSONObject().apply {
        values.forEach { (key, value) -> put(key, value) }
    }

private const val ACTIVE_TURN = "active"
private const val COMPLETE_TURN = "complete"

internal data class Conversation(
    val entries: List<JSONObject> = emptyList(),
    val turns: Map<String, String> = emptyMap(),
    val cursor: String? = null,
    val prompts: List<JSONObject> = emptyList(),
) {
    val streaming: Boolean get() = ACTIVE_TURN in turns.values

    fun accept(
        receipt: JSONObject,
        text: String,
    ): Conversation {
        val turn = receipt.string("turnId")
        val input = receipt.string("inputId")
        if (turn.isEmpty() || input.isEmpty()) return this
        val updatedTurns = if (turn in turns) turns else turns + (turn to ACTIVE_TURN)
        val updatedEntries = entries.toMutableList()
        if (entries.none { it.string("id") == input }) {
            val firstReply = entries.indexOfFirst { it.string("turnId") == turn }
            val userMessage =
                json("kind" to "message", "id" to input, "role" to "user", "text" to text, "turnId" to turn)
            updatedEntries.add(if (firstReply < 0) entries.size else firstReply, userMessage)
        }
        return copy(entries = updatedEntries, turns = updatedTurns)
    }

    fun apply(record: ChatStreamRecord.Event): Conversation {
        val event = record.data
        val payload = event.optJSONObject("payload") ?: return this
        val turn = event.string("turnId")
        val message = event.string("messageId")
        val surface = event.string("surfaceId")
        val committed = payload.optJSONObject("surface")
        val next =
            when (event.string("type")) {
                "text_delta" -> {
                    val text = entries.firstOrNull { it.string("id") == message }?.string("text").orEmpty()
                    copy(
                        entries =
                            replace(
                                message,
                                json(
                                    "kind" to "message",
                                    "id" to message,
                                    "text" to text + payload.string("text"),
                                    "turnId" to turn,
                                ),
                            ),
                        turns = turns + (turn to ACTIVE_TURN),
                    )
                }
                "surface_commit" -> {
                    val revision = committed?.optInt("revision") ?: 0
                    val previous = entries.firstOrNull { it.string("id") == surface }
                    if (committed == null || (previous?.optInt("revision") ?: -1) >= revision) {
                        this
                    } else {
                        copy(
                            entries = replace(surface, surfaceEntry(committed).put("turnId", turn)),
                            turns = turns + (turn to ACTIVE_TURN),
                        )
                    }
                }
                "prompt_resolved" -> {
                    val followUp = payload.string("followUpTurnId")
                    val nextTurns = if (followUp.isNotEmpty()) turns + (followUp to ACTIVE_TURN) else turns
                    settle(event.string("promptId"), payload, payload.optInt("revision")).copy(turns = nextTurns)
                }
                "surface_begin", "surface_part" -> copy(turns = turns + (turn to ACTIVE_TURN))
                "turn_complete", "turn_error" -> copy(turns = turns + (turn to COMPLETE_TURN))
                else -> this
            }
        return next.copy(cursor = record.cursor ?: cursor)
    }

    fun settle(
        pid: String,
        payload: JSONObject,
        revision: Int,
    ): Conversation =
        copy(
            entries =
                entries.map { entry ->
                    val card = entry.optJSONObject("surface")
                    val surface = payload.string("surfaceId")
                    val matchingSurface = surface.isEmpty() || entry.string("id") == surface
                    val matchingRevision = card?.string("promptId") == pid && entry.optInt("revision") == revision
                    if (matchingSurface && matchingRevision && entry.string("status") == "open"
                    ) {
                        JSONObject(entry.toString()).apply {
                            put("status", payload.string("status").ifEmpty { "settled" })
                            put("settlement", payload.optJSONObject("settlement"))
                        }
                    } else {
                        entry
                    }
                },
        )

    private fun replace(
        id: String,
        value: JSONObject,
    ): List<JSONObject> =
        if (entries.any { it.string("id") == id }) {
            entries.map { if (it.string("id") == id) value else it }
        } else {
            entries + value
        }

    fun serialize(): JSONObject =
        json(
            "entries" to JSONArray(entries),
            "activeTurns" to JSONArray(turns.map { (id, state) -> json("turnId" to id, "state" to state) }),
            "eventWatermark" to cursor,
            "promptStates" to JSONArray(prompts),
        )

    companion object {
        fun from(snapshot: JSONObject): Conversation =
            Conversation(
                entries = snapshot.optJSONArray("entries").objects(),
                turns =
                    (snapshot.optJSONArray("activeTurns").objects() + snapshot.optJSONArray("finishedTurns").objects())
                        .associate { it.string("turnId") to it.string("state") },
                cursor = snapshot.opt("eventWatermark")?.takeUnless { it == JSONObject.NULL }?.toString(),
                prompts = snapshot.optJSONArray("promptStates").objects(),
            )
    }
}

internal fun surfaceEntry(surface: JSONObject): JSONObject =
    json(
        "kind" to "surface",
        "id" to surface.string("surfaceId"),
        "surface" to surface,
        "revision" to surface.optInt("revision"),
        "status" to "open",
    )

internal class ChatCache(context: Context, baseUrl: String, bearer: String) {
    private val cipher = AndroidKeystoreCipher("horizon_chat_history")
    private val identity =
        MessageDigest.getInstance("SHA-256")
            .digest("$baseUrl\u0000$bearer".toByteArray())
            .joinToString("") { "%02x".format(it) }
    private val file = AtomicFile(File(context.noBackupFilesDir, "chat-$identity"))

    suspend fun load(): JSONObject =
        withContext(Dispatchers.IO) {
            synchronized(lock) {
                runCatching { JSONObject(cipher.decrypt(file.readFully()).decodeToString()) }.getOrElse { JSONObject() }
            }
        }

    suspend fun save(data: JSONObject) =
        withContext(Dispatchers.IO) {
            synchronized(lock) {
                runCatching {
                    val encrypted = cipher.encrypt(data.toString().toByteArray())
                    val output = file.startWrite()
                    try {
                        output.write(encrypted)
                        file.finishWrite(output)
                    } catch (error: IOException) {
                        file.failWrite(output)
                        throw error
                    }
                }
            }
            Unit
        }

    private companion object {
        val lock = Any()
    }
}
