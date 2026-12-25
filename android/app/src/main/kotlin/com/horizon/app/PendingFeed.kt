package com.horizon.app

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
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
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONObject
import java.io.IOException

internal data class PendingEntry(val target: PendingTarget, val openedAt: String, val revision: Int?)

internal data class PendingState(
    val count: Int = 0,
    val items: List<PendingEntry> = emptyList(),
    val interval: Int = DEFAULT_FOLLOW_UP_SECONDS,
) {
    val oldest: PendingTarget? get() = items.firstOrNull()?.target
}

internal class PendingFeed(
    private val notifier: PendingNotifier,
    private val followUp: PendingFollowUp,
) {
    val state = MutableStateFlow(PendingState())
    val permissionNeeded = MutableStateFlow(false)
    var bannerDismissed by mutableStateOf(false)
        private set
    private var requested = false
    private var receivedSnapshot = false
    private val sync = Mutex()

    fun requestPermission(): Boolean {
        if (!permissionNeeded.value || requested || !notifier.needsPermission()) return false
        requested = true
        permissionNeeded.value = false
        return true
    }

    fun dismissBanner() {
        bannerDismissed = true
    }

    fun refreshNotification() {
        notifier.show(state.value.count, state.value.oldest)
    }

    fun clear() {
        receivedSnapshot = false
        bannerDismissed = false
        followUp.clear()
        state.value = PendingState()
        permissionNeeded.value = false
        refreshNotification()
    }

    suspend fun collect(gateway: ChatGateway): Unit =
        coroutineScope {
            val updates = Channel<Unit>(Channel.CONFLATED)
            val streams = mutableMapOf<String, Job>()
            launch {
                while (true) {
                    // Discover conversations created by other clients, which have no existing stream.
                    updates.trySend(Unit)
                    delay(DISCOVERY_MILLIS)
                }
            }
            while (updates.receiveCatching().isSuccess) {
                try {
                    val body = refresh(gateway)
                    val ids =
                        body.optJSONArray("conversations").objects().map { it.getString("conversationId") }.toSet()
                    (streams.keys - ids).forEach { streams.remove(it)?.cancel() }
                    (ids - streams.keys).forEach { cid ->
                        streams[cid] = launch { watch(gateway, cid, updates) }
                    }
                } catch (_: IOException) {
                    delay(RETRY_MILLIS)
                    updates.trySend(Unit)
                }
            }
        }

    suspend fun fire(
        gateway: ChatGateway,
        pid: String,
    ): Boolean {
        if (!receivedSnapshot) {
            try {
                refresh(gateway)
            } catch (_: IOException) {
                // The last authoritative snapshot remains usable offline.
            }
        }
        return followUp.fire(pid)
    }

    private suspend fun refresh(gateway: ChatGateway): JSONObject =
        sync.withLock {
            gateway.request("/v1/conversations").also {
                if (it.has("pendingCount")) applySnapshot(it)
            }
        }

    private fun applySnapshot(body: JSONObject) {
        val next =
            PendingState(
                body.getInt("pendingCount"),
                body.optJSONArray("pendingItems").objects().map {
                    PendingEntry(
                        PendingTarget(it.getString("conversationId"), it.getString("promptId")),
                        it.getString("openedAt"),
                        if (it.isNull("revision")) null else it.getInt("revision"),
                    )
                },
                body.getInt("followUpIntervalSeconds"),
            )
        val previous = state.value
        val hasNewItem = receivedSnapshot && next.items.any { it !in previous.items }
        if (hasNewItem && !requested && notifier.needsPermission()) {
            permissionNeeded.value = true
        }
        if (previous.items != next.items) bannerDismissed = false
        state.value = next
        if (!receivedSnapshot || previous != next) {
            followUp.reconcile(next)
            refreshNotification()
        }
        receivedSnapshot = true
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
                        is ChatStreamRecord.Event -> {
                            if (record.data.optString("type") in transitions) updates.trySend(Unit)
                        }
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
