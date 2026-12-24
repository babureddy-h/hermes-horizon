@file:Suppress("FunctionNaming", "ktlint:standard:function-naming")

package com.horizon.app.chat

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.unit.dp
import com.horizon.app.GatewayIdentity
import com.horizon.ui.ThemeRegistry
import org.json.JSONObject

@Composable
internal fun ChatScreen(
    controller: ChatController,
    identity: GatewayIdentity?,
    onBack: () -> Unit,
) {
    BackHandler(onBack = onBack)
    DisposableEffect(controller) { onDispose(controller::stop) }
    LaunchedEffect(controller) { controller.start() }
    Column(
        Modifier.fillMaxSize().navigationBarsPadding().imePadding().padding(horizontal = ThemeRegistry.spacing.sm.dp)
            .chatTag("horizon_chat_screen"),
        verticalArrangement = Arrangement.spacedBy(ThemeRegistry.spacing.xs.dp),
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(ThemeRegistry.spacing.sm.dp),
        ) {
            ChatAction("Home", "horizon_chat_home", onClick = onBack)
            if (controller.unavailable) {
                ChatAction("Retry", "horizon_retry_button", onClick = controller::retry)
            }
            if (controller.current.streaming && controller.online) {
                Text("Streaming…", Modifier.chatTag("horizon_chat_streaming"))
            }
        }
        if (identity != null) {
            Text(
                if (identity.role == "OWNER") "Owner" else "Secondary",
                Modifier.chatTag("horizon_identity_${identity.personId} horizon_role_${identity.role.lowercase()}"),
            )
        }
        ConversationList(controller)
        ChatThread(controller, identity?.role != "OWNER", Modifier.weight(1f))
        Composer(controller)
    }
}

@Composable
private fun ChatThread(
    controller: ChatController,
    restrictOwnerActions: Boolean,
    modifier: Modifier,
) {
    val cid = controller.selected
    val current = controller.current
    val scroll = key(cid) { rememberScrollState() }
    LaunchedEffect(cid, current.entries.size, controller.challenge) {
        scroll.scrollTo(scroll.maxValue)
    }
    Column(
        modifier.fillMaxWidth().chatTag("horizon_chat_thread").verticalScroll(scroll),
        verticalArrangement = Arrangement.spacedBy(ThemeRegistry.spacing.xs.dp),
    ) {
        for (entry in current.entries) {
            val id = entry.string("id")
            key(cid, entry.string("kind"), id, entry.optInt("revision")) {
                if (entry.string("kind") == "message") {
                    Text(entry.string("text"), Modifier.fillMaxWidth().chatTag("horizon_message_$id"))
                } else {
                    RenderChatSurface(controller, entry, restrictOwnerActions)
                }
            }
        }
        controller.challenge?.let { prompt ->
            key(cid, prompt.id) { SecretCard(prompt, controller::finishSecret) }
        }
        controller.failures[cid]?.let {
            Text(it, Modifier.chatTag("horizon_submission_failed"), color = MaterialTheme.colorScheme.error)
        }
    }
}

@Composable
private fun RenderChatSurface(
    controller: ChatController,
    entry: JSONObject,
    restrictOwnerActions: Boolean,
) {
    val surface = entry.optJSONObject("surface") ?: return
    if (restrictOwnerActions && surface.string("componentType") == "approval" && surface.optBoolean("ownerOnly")) {
        val surfaceId = surface.string("surfaceId")
        Text("Owner-only action", Modifier.fillMaxWidth().chatTag("horizon_restricted_$surfaceId"))
    } else {
        val promptId = surface.string("promptId")
        val prompt =
            controller.current.prompts.firstOrNull {
                it.string("promptId") == promptId && it.optInt("revision") == entry.optInt("revision")
            }
        ChatSurface(
            entry,
            prompt?.optDouble("expiresAt", 0.0) ?: 0.0,
            promptId.isNotEmpty() && controller.submitting(promptId),
            controller::answer,
        )
    }
}

@Composable
private fun Composer(controller: ChatController) {
    val focus = LocalFocusManager.current
    val keyboard = LocalSoftwareKeyboardController.current
    val cid = controller.selected
    var composer by remember(cid) { mutableStateOf("") }

    Row(
        Modifier.fillMaxWidth().padding(bottom = ThemeRegistry.spacing.xs.dp),
        horizontalArrangement = Arrangement.spacedBy(ThemeRegistry.spacing.sm.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        ChatField(composer, { composer = it }, "horizon_composer_field", "Message", Modifier.weight(1f))
        ChatAction(
            "Send",
            "horizon_composer_send",
            enabled = composer.isNotBlank() && (controller.online || controller.unavailable),
        ) {
            val text = composer
            if (text.isNotBlank()) {
                composer = ""
                focus.clearFocus()
                keyboard?.hide()
                controller.send(text)
            }
        }
    }
}

@Composable
private fun ConversationList(controller: ChatController) {
    Row(
        Modifier.fillMaxWidth().chatTag("horizon_conversation_list").horizontalScroll(rememberScrollState()),
        horizontalArrangement = Arrangement.spacedBy(ThemeRegistry.spacing.sm.dp),
    ) {
        for (item in controller.conversations) {
            val cid = item.string("conversationId")
            Column {
                ChatAction(
                    item.string("title"),
                    "horizon_conversation_item_$cid",
                    selected = cid == controller.selected,
                    onClick = { controller.select(cid) },
                )
                if (controller.online) {
                    Text(item.optInt("pendingCount").toString(), Modifier.chatTag("horizon_pending_count_$cid"))
                } else {
                    Text(
                        "pending status unavailable until sync",
                        Modifier.chatTag("horizon_pending_unavailable_$cid"),
                        style = MaterialTheme.typography.labelSmall,
                    )
                }
            }
        }
    }
}

@Composable
private fun SecretCard(
    prompt: SecretPrompt,
    finish: (SecretPrompt, String?) -> Unit,
) {
    var value by remember { mutableStateOf("") }
    val focus = LocalFocusManager.current
    val keyboard = LocalSoftwareKeyboardController.current
    val tag = "horizon_secret_${prompt.surface}"
    val complete: (String?) -> Unit = {
        value = ""
        focus.clearFocus()
        keyboard?.hide()
        finish(prompt, it)
    }
    Column(verticalArrangement = Arrangement.spacedBy(ThemeRegistry.spacing.xs.dp)) {
        Text(prompt.title, style = MaterialTheme.typography.titleSmall)
        if (prompt.description.isNotEmpty()) Text(prompt.description)
        SecretField("${tag}_field") { value = it }
        Row(horizontalArrangement = Arrangement.spacedBy(ThemeRegistry.spacing.sm.dp)) {
            ChatAction("Submit", "${tag}_submit") { if (value.isNotBlank()) complete(value) }
            ChatAction("Dismiss", "${tag}_dismiss") { complete(null) }
        }
    }
}

@Composable
internal fun PlaygroundScreen(
    surface: JSONObject,
    onBack: () -> Unit,
) {
    BackHandler(onBack = onBack)
    Box(Modifier.fillMaxSize().navigationBarsPadding().chatTag("horizon_playground_screen")) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(ThemeRegistry.spacing.sm.dp)) {
            ChatAction("Home", "horizon_playground_home", onClick = onBack)
            key(surface) {
                ChatSurface(surfaceEntry(surface), 0.0, false) { _, _ -> }
            }
        }
    }
}
