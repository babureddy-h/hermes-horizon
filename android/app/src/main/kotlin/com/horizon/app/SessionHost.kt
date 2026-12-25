package com.horizon.app

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.horizon.app.chat.ChatScreen
import com.horizon.app.chat.PlaygroundScreen
import com.horizon.core.network.ConnectionStatus
import com.horizon.core.session.SessionController
import com.horizon.core.session.SessionState
import com.horizon.feature.onboarding.ReEntryScreen
import com.horizon.feature.onboarding.SetupScreen
import com.horizon.feature.settings.HostEditScreen
import com.horizon.ui.CardSurface
import com.horizon.ui.ConnectionLightState
import com.horizon.ui.ConnectionStatusLight
import com.horizon.ui.PrimaryButton
import com.horizon.ui.ThemeRegistry
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch

/**
 * Routes the session and keeps gateway status above every paired screen
 * (S06 #14, R-004). UNPAIRED and LOCKED_OUT destinations are wrapped in
 * [UnlockedDestination] so the frozen `horizon_unlocked` marker rides at the
 * root of ANY unlocked destination regardless of pairing state (D-002).
 */
@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
fun SessionHost(
    controller: SessionController,
    connectionStatus: StateFlow<ConnectionStatus>,
    app: HorizonApp? = null,
) {
    val state by controller.state.collectAsStateWithLifecycle()
    val rejection = app?.accessRejection?.collectAsStateWithLifecycle()?.value
    if (rejection != null) {
        UnlockedDestination { AccessLockout(rejection) }
        return
    }
    when (state) {
        SessionState.UNKNOWN -> StatusPlaceholder(text = PREPARING_TEXT, tag = DESC_PREPARING)
        SessionState.UNPAIRED -> UnlockedDestination { SetupScreen() }
        SessionState.PAIRED -> {
            val status by connectionStatus.collectAsStateWithLifecycle()
            Column(
                modifier = Modifier.fillMaxSize().background(ThemeRegistry.colorScheme.background),
            ) {
                ConnectionStatusLight(
                    state = status.toLightState(),
                    modifier = Modifier.padding(ThemeRegistry.spacing.md.dp),
                )
                PairedHome(controller, app)
            }
        }
        SessionState.LOCKED_OUT -> UnlockedDestination { ReEntryScreen() }
    }
}

@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
private fun AccessLockout(message: String) {
    var reenter by remember { mutableStateOf(false) }
    if (reenter) {
        ReEntryScreen()
    } else {
        Column(
            Modifier.fillMaxSize().padding(ThemeRegistry.lockScreenPadding)
                .semantics { contentDescription = "horizon_access_revoked" },
            verticalArrangement = Arrangement.Center,
        ) {
            Text(message, style = ThemeRegistry.typography.bodyLarge)
            PrimaryButton(label = "Enter new device token", onClick = { reenter = true })
        }
    }
}

private fun ConnectionStatus.toLightState(): ConnectionLightState =
    when (this) {
        ConnectionStatus.CONNECTED -> ConnectionLightState.CONNECTED
        ConnectionStatus.DEGRADED -> ConnectionLightState.UNSTABLE
        ConnectionStatus.OFFLINE -> ConnectionLightState.OFFLINE
        ConnectionStatus.UNKNOWN -> ConnectionLightState.CHECKING
    }

@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
private fun StatusPlaceholder(
    text: String,
    tag: String,
) {
    Box(
        modifier =
            Modifier
                .fillMaxSize()
                .background(ThemeRegistry.colorScheme.background)
                .padding(ThemeRegistry.lockScreenPadding)
                .semantics { contentDescription = tag },
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = text,
            style = ThemeRegistry.typography.bodyLarge,
            color = ThemeRegistry.palette.inkMuted,
        )
    }
}

/**
 * D-002 contract host: SessionHost is only composed by LockGate under
 * AuthState.UNLOCKED, so everything rendered inside this wrapper sits behind
 * the ACTUAL unlock — the marker can never surface on a locked screen.
 * Wrapping the unpaired and re-entry destinations puts `horizon_unlocked` at
 * the root of the unlocked destination regardless of session/pairing state
 * (frozen S02 seam marker). The paired home keeps its own single marker on
 * PairedHomeBody, so no branch ever emits the marker twice.
 */
@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
private fun UnlockedDestination(content: @Composable () -> Unit) {
    Box(
        modifier =
            Modifier
                .fillMaxSize()
                .semantics { contentDescription = DESC_UNLOCKED },
    ) {
        content()
    }
}

/** Paired landing: shows the host and toggles between the home card and the host editor. */
@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
private fun PairedHome(
    controller: SessionController,
    app: HorizonApp?,
) {
    val scope = rememberCoroutineScope()
    val seam = app?.seamChat?.collectAsStateWithLifecycle()?.value
    val identity = app?.identity?.collectAsStateWithLifecycle()?.value
    val playground = app?.playground?.collectAsStateWithLifecycle()?.value
    val isOwner = identity?.role == "OWNER"
    val link = app?.pendingLink?.collectAsStateWithLifecycle()?.value
    val target = link?.takeIf { it.authRejections == app.authController.rejections.value }?.target
    var chat by remember { mutableStateOf(app?.isSeamChat(seam) == true || target != null) }
    LaunchedEffect(target) {
        if (target != null) chat = true
    }
    LaunchedEffect(seam) {
        if (app?.isSeamChat(seam) == true) chat = true
    }
    var editing by remember { mutableStateOf(false) }
    val chatController =
        remember(chat, seam, controller.knownHostOrNull(), controller.knownPort()) {
            if (chat) app?.chatController(scope) else null
        }
    if (BuildConfig.SEAM_ENABLED && isOwner && playground != null) {
        UnlockedDestination { PlaygroundScreen(playground) { app?.playground?.value = null } }
    } else if (chatController != null) {
        UnlockedDestination {
            ChatScreen(chatController, identity, app?.pendingFeed, target, { app?.pendingLink?.value = null }) {
                chat = false
            }
        }
    } else if (editing) {
        HostEditScreen(onDone = { editing = false }, showMeshConsent = isOwner)
    } else {
        PairedHomeBody(controller = controller, onEdit = { editing = true }, onChat = app?.let { { chat = true } })
    }
}

@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
private fun PairedHomeBody(
    controller: SessionController,
    onEdit: () -> Unit,
    onChat: (() -> Unit)?,
) {
    val scope = rememberCoroutineScope()
    Box(
        modifier =
            Modifier
                .fillMaxSize()
                .background(ThemeRegistry.colorScheme.background)
                .padding(ThemeRegistry.lockScreenPadding)
                .semantics { contentDescription = DESC_UNLOCKED },
        contentAlignment = Alignment.Center,
    ) {
        CardSurface(
            modifier =
                Modifier
                    .fillMaxWidth()
                    .widthIn(max = ThemeRegistry.maxCardWidth)
                    .semantics { contentDescription = DESC_PAIRED_HOME },
        ) {
            Column(
                modifier = Modifier.fillMaxWidth(),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center,
            ) {
                Text(
                    text = PAIRED_TITLE,
                    style = ThemeRegistry.typography.headlineLarge,
                    color = ThemeRegistry.palette.ink,
                )
                Spacer(modifier = Modifier.height(ThemeRegistry.spacing.sm.dp))
                Text(
                    text = controller.knownHostOrNull().orEmpty(),
                    style = ThemeRegistry.typography.bodyLarge,
                    color = ThemeRegistry.palette.inkMuted,
                )
                Spacer(modifier = Modifier.height(ThemeRegistry.spacing.xl.dp))
                onChat?.let { OpenChatButton(it) }
                PrimaryButton(
                    label = EDIT_LABEL,
                    onClick = onEdit,
                    modifier =
                        Modifier
                            .fillMaxWidth()
                            .semantics { contentDescription = DESC_EDIT },
                )
                Spacer(modifier = Modifier.height(ThemeRegistry.spacing.sm.dp))
                PrimaryButton(
                    label = REMOVE_LABEL,
                    onClick = { scope.launch(Dispatchers.IO) { controller.forget() } },
                    modifier =
                        Modifier
                            .fillMaxWidth()
                            .semantics { contentDescription = DESC_REMOVE },
                )
            }
        }
    }
}

@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
private fun OpenChatButton(onChat: () -> Unit) {
    PrimaryButton(
        label = "Chat",
        onClick = onChat,
        modifier = Modifier.fillMaxWidth().semantics { contentDescription = "horizon_open_chat" },
    )
    Spacer(modifier = Modifier.height(ThemeRegistry.spacing.sm.dp))
}

private const val PREPARING_TEXT = "Preparing…"
private const val PAIRED_TITLE = "Horizon"
private const val EDIT_LABEL = "Edit Mac address"
private const val REMOVE_LABEL = "Remove credentials"
private const val DESC_UNLOCKED = "horizon_unlocked"
private const val DESC_PAIRED_HOME = "horizon_paired_home"
private const val DESC_EDIT = "horizon_settings_edit_button"
private const val DESC_REMOVE = "horizon_remove_credentials_button"
private const val DESC_PREPARING = "horizon_session_preparing"
