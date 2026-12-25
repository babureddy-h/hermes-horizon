package com.horizon.app

import com.horizon.app.chat.ChatGateway
import com.horizon.app.chat.ChatStreamRecord
import com.horizon.app.chat.conversationPath
import com.horizon.app.chat.objects
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.io.IOException

internal data class PendingEntry(val target: PendingTarget, val openedAt: String)

internal data class PendingState(
    val count: Int = 0,
    val items: List<PendingEntry> = emptyList(),
    val interval: Int = 180,
) {
    val oldest: PendingTarget? get() = items.firstOrNull()?.target
}

internal class PendingFeed(private val notifier: PendingNotifier) {
    val state = MutableStateFlow(PendingState())
    val permissionNeeded = MutableStateFlow(false)
    private var requested = false

    fun requestPermission(): Boolean {
        if (!permissionNeeded.value || requested || !notifier.needsPermission()) return false
        requested = true
        permissionNeeded.value = false
        return true
    }

    fun refreshNotification() {
        notifier.show(state.value.count, state.value.oldest)
    }

    fun clear() {
        state.value = PendingState()
        permissionNeeded.value = false
        refreshNotification()
    }

    suspend fun collect(gateway: ChatGateway): Unit =
        coroutineScope {
            val updates = Channel<Unit>(Channel.CONFLATED)
            val streams = mutableMapOf<String, Job>()
            var initial = true
            launch {
                while (true) {
                    // Discover conversations created by other clients, which have no existing stream.
                    updates.trySend(Unit)
                    delay(DISCOVERY_MILLIS)
                }
            }
            for (update in updates) {
                try {
                    val body = gateway.request("/v1/conversations")
                    val ids = body.optJSONArray("conversations").objects().map { it.getString("conversationId") }.toSet()
                    (streams.keys - ids).forEach { streams.remove(it)?.cancel() }
                    (ids - streams.keys).forEach { cid -> streams[cid] = launch { watch(gateway, cid, updates) } }
                    if (!body.has("pendingCount")) continue
                    applySnapshot(body, initial)
                    initial = false
                } catch (_: IOException) {
                    delay(RETRY_MILLIS)
                    updates.trySend(Unit)
                }
            }
        }

    private fun applySnapshot(
        body: JSONObject,
        initial: Boolean,
    ) {
        val next =
            PendingState(
                body.getInt("pendingCount"),
                body.optJSONArray("pendingItems").objects().map {
                    PendingEntry(PendingTarget(it.getString("conversationId"), it.getString("promptId")), it.getString("openedAt"))
                },
                body.getInt("followUpIntervalSeconds"),
            )
        val previous = state.value
        if (!initial && !requested && notifier.needsPermission() && next.items.any { it !in previous.items }) {
            permissionNeeded.value = true
        }
        state.value = next
        if (initial || previous != next) refreshNotification()
    }

    private suspend fun watch(
        gateway: ChatGateway,
        cid: String,
        updates: Channel<Unit>,
    ) {
        while (true) {
            try {
                val snapshot = gateway.request(conversationPath(cid))
                val cursor = snapshot.optString("eventWatermark").takeUnless { it.isBlank() || it == "0" }
                gateway.events(cid, cursor).collect { record ->
                    when (record) {
                        ChatStreamRecord.Connected -> updates.trySend(Unit)
                        is ChatStreamRecord.Event -> if (record.data.optString("type") in transitions) updates.trySend(Unit)
                    }
                }
            } catch (_: IOException) {
                delay(RETRY_MILLIS)
            }
        }
    }

    private companion object {
        const val DISCOVERY_MILLIS = 15_000L
        const val RETRY_MILLIS = 1_000L
        val transitions = setOf("surface_commit", "prompt_resolved", "secret_prompt", "secret_prompt_closed")
    }
}
