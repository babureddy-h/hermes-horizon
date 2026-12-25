package com.horizon.app.chat

import android.net.Uri
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.horizon.app.PendingTarget
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.time.Instant
import java.util.UUID

internal data class SecretPrompt(val id: String, val surface: String, val title: String, val description: String)

private const val INITIAL_RETRY_MILLIS = 1500L
private const val RECONNECT_RETRY_MILLIS = 10_000L

@Suppress("TooManyFunctions")
internal class ChatController(
    private val gateway: ChatGateway,
    private val cache: ChatCache,
    private val scope: CoroutineScope,
) {
    private data class Submission(val cid: String, val path: String, val body: JSONObject, val prompt: String?)

    var conversations by mutableStateOf<List<JSONObject>>(emptyList())
        private set
    var selected by mutableStateOf("conv-1")
        private set
    private var history by mutableStateOf<Map<String, Conversation>>(emptyMap())
    var online by mutableStateOf(false)
        private set
    var unavailable by mutableStateOf(false)
        private set
    var challenge by mutableStateOf<SecretPrompt?>(null)
        private set
    var failures by mutableStateOf<Map<String, String>>(emptyMap())
        private set
    private var pending by mutableStateOf<List<Submission>>(emptyList())
    private var stream: Job? = null
    private var sender: Job? = null
    private var started = false
    var scrollTarget by mutableStateOf<PendingTarget?>(null)
        private set
    val current: Conversation get() = history[selected] ?: Conversation()

    suspend fun start() {
        val data = cache.load()
        conversations = data.optJSONArray("conversations").objects()
        val saved = data.optJSONObject("history")
        history = saved?.keys()?.asSequence()?.associateWith { Conversation.from(saved.getJSONObject(it)) }.orEmpty()
        selected = scrollTarget?.conversationId ?: data.string("selected").ifEmpty { selected }
        started = true
        reconnect(selected, snapshotFirst = true)
    }

    fun stop() {
        online = false
        challenge = null
        stream?.cancel()
        sender?.cancel()
    }

    fun navigate(target: PendingTarget) {
        scrollTarget = target
        if (started && target.conversationId != selected) reconnect(target.conversationId, snapshotFirst = true)
    }

    fun select(cid: String) {
        scrollTarget = null
        if (cid == selected) return
        reconnect(cid, snapshotFirst = true)
    }

    fun retry() = reconnect(selected, snapshotFirst = false)

    private fun reconnect(
        cid: String,
        snapshotFirst: Boolean,
    ) {
        val previous = stream
        previous?.cancel()
        online = false
        challenge = null
        selected = cid
        stream =
            scope.launch {
                previous?.cancelAndJoin()
                var snapshot = snapshotFirst || history[cid]?.cursor == null
                var recovering = false
                while (true) {
                    try {
                        if (snapshot) {
                            loadActiveConversation()
                        }
                        snapshot = false
                        val active = selected
                        gateway.events(active, history[active]?.cursor).collect { record ->
                            when (record) {
                                ChatStreamRecord.Connected -> {
                                    if (recovering || unavailable) {
                                        refreshList()
                                        persist()
                                    }
                                    online = true
                                    unavailable = false
                                    recovering = true
                                    flush()
                                }
                                is ChatStreamRecord.Event -> onEvent(active, record)
                            }
                        }
                        throw IOException("Event stream closed")
                    } catch (cancelled: CancellationException) {
                        throw cancelled
                    } catch (error: IOException) {
                        online = false
                        unavailable = true
                        challenge = null
                        snapshot = snapshot || (error as? GatewayStatus)?.code == HttpURLConnection.HTTP_CONFLICT
                        delay(if (recovering) RECONNECT_RETRY_MILLIS else INITIAL_RETRY_MILLIS)
                    }
                }
            }
    }

    private suspend fun onEvent(
        cid: String,
        record: ChatStreamRecord.Event,
    ) {
        val event = record.data
        val payload = event.optJSONObject("payload")
        if (payload == null || event.string("version") != "a2ui_v1" || event.string("conversationId") != cid) return
        when (val type = event.string("type")) {
            "secret_prompt" -> {
                challenge = payload.secretChallenge()
                applyReplayable(cid, record, type, payload)
            }
            "secret_prompt_closed" -> {
                if (challenge?.id == payload.string("promptId")) {
                    challenge = secretFromSnapshot(gateway.request(conversationPath(cid)))
                }
                applyReplayable(cid, record, type, payload)
            }
            else -> applyReplayable(cid, record, type, payload)
        }
    }

    private suspend fun applyReplayable(
        cid: String,
        record: ChatStreamRecord.Event,
        type: String,
        payload: JSONObject,
    ) {
        val previous = history[cid] ?: Conversation()
        if (record.cursor == null || record.cursor == previous.cursor) return
        val updated = previous.apply(record)
        history = history + (cid to updated)
        if (payload.optJSONObject("surface")?.string("componentType") == "approval") {
            val snapshot = gateway.request(conversationPath(cid))
            val prompts = snapshot.optJSONArray("promptStates").objects()
            val current = history[cid] ?: updated
            history = history + (cid to current.copy(prompts = prompts))
        }
        if (type in setOf("turn_complete", "turn_error", "surface_commit", "prompt_resolved")) refreshList()
        persist()
    }

    private suspend fun loadActiveConversation() {
        refreshList()
        if (conversations.isEmpty()) createFirstConversation()
        val active =
            selected.takeIf { id -> conversations.any { it.string("conversationId") == id } }
                ?: conversations.firstOrNull()?.string("conversationId") ?: selected
        selected = active
        val snapshot = gateway.request(conversationPath(active))
        history = history + (active to Conversation.from(snapshot))
        challenge = secretFromSnapshot(snapshot)
        persist()
    }

    private fun secretFromSnapshot(snapshot: JSONObject): SecretPrompt? {
        val secrets = snapshot.optJSONArray("pendingItems").objects().filter { it.string("kind") == "secret" }
        val requested = secrets.firstOrNull { it.string("promptId") == scrollTarget?.promptId }
        return (requested ?: secrets.firstOrNull())?.secretChallenge()
    }

    private fun JSONObject.secretChallenge(): SecretPrompt =
        SecretPrompt(
            string("promptId"),
            string("surfaceId"),
            string("title").ifEmpty { "Secret requested" },
            string("description"),
        )

    private suspend fun createFirstConversation() {
        val path = "/v1/conversations"
        try {
            gateway.request(path, "POST", json("conversationId" to "conv-1", "title" to "Main"))
        } catch (error: GatewayStatus) {
            if (error.code !in setOf(HttpURLConnection.HTTP_NOT_FOUND, HttpURLConnection.HTTP_CONFLICT)) throw error
            refreshList()
            if (conversations.isEmpty()) gateway.request(path, "POST", json("title" to "Main"))
        }
        refreshList()
    }

    private suspend fun refreshList() {
        conversations = gateway.request("/v1/conversations").optJSONArray("conversations").objects()
    }

    private suspend fun persist() {
        cache.save(
            json(
                "conversations" to JSONArray(conversations),
                "selected" to selected,
                "history" to JSONObject(history.mapValues { it.value.serialize() }),
            ),
        )
    }

    fun send(text: String) {
        val body = json("clientMsgId" to newId(), "text" to text, "queuedAt" to Instant.now().toString())
        enqueue("${conversationPath(selected)}/messages", body, null)
    }

    fun submitting(pid: String): Boolean = pending.any { it.cid == selected && it.prompt == pid }

    fun answer(
        surface: JSONObject,
        answer: JSONObject,
    ) {
        val pid = surface.string("promptId")
        val status = current.entries.firstOrNull { it.string("id") == surface.string("surfaceId") }
        val openRevision = status?.takeIf { it.string("status") == "open" }?.optInt("revision")
        if (pid.isEmpty() || submitting(pid) || openRevision != surface.optInt("revision")) return
        val body = json("clientMsgId" to newId(), "promptRevision" to surface.optInt("revision"), "answer" to answer)
        enqueue("${conversationPath(selected)}/prompts/${Uri.encode(pid)}/responses", body, pid)
    }

    private fun enqueue(
        path: String,
        body: JSONObject,
        prompt: String?,
    ) {
        failures = failures - selected
        pending = pending + Submission(selected, path, body, prompt)
        flush()
    }

    private fun flush() {
        if (!online || sender?.isActive == true || pending.isEmpty()) return
        sender =
            scope.launch {
                while (online && pending.isNotEmpty()) {
                    val item = pending.first()
                    try {
                        deliver(item)
                    } catch (_: IOException) {
                        unavailable = true
                        retry()
                    }
                }
            }
    }

    private suspend fun deliver(item: Submission) {
        try {
            val receipt = gateway.request(item.path, "POST", item.body, item.body.string("clientMsgId"))
            val conversation = history[item.cid]
            if (conversation != null) {
                val updated =
                    if (item.prompt == null) {
                        conversation.accept(receipt, item.body.string("text"))
                    } else {
                        conversation.settle(item.prompt, receipt, item.body.optInt("promptRevision"))
                    }
                history = history + (item.cid to updated)
                persist()
            }
            pending = pending - item
        } catch (error: GatewayStatus) {
            if (error.code >= HttpURLConnection.HTTP_INTERNAL_ERROR) throw error
            pending = pending - item
            failures = failures + (item.cid to "The gateway rejected this submission.")
            if (error.code == HttpURLConnection.HTTP_CONFLICT && item.cid == selected) {
                reconnect(selected, snapshotFirst = true)
            }
        }
    }

    fun finishSecret(
        prompt: SecretPrompt,
        value: String?,
    ) {
        if (challenge != prompt || !online) return
        val path = "${conversationPath(selected)}/secret-prompts/${Uri.encode(prompt.id)}"
        challenge = null
        scope.launch {
            try {
                if (value == null) {
                    gateway.request(path, "DELETE")
                } else {
                    gateway.request("$path/response", "POST", json("clientMsgId" to newId(), "value" to value))
                }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: IOException) {
                // A secret challenge ends locally after one attempt.
            }
        }
    }

    private fun newId() = UUID.randomUUID().toString()
}
