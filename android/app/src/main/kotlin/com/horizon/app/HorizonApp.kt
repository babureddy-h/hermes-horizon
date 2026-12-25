package com.horizon.app

import android.app.Application
import android.app.KeyguardManager
import android.content.Context
import android.content.IntentFilter
import android.os.Build
import android.os.SystemClock
import android.util.Log
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.ProcessLifecycleOwner
import com.horizon.app.chat.ChatCache
import com.horizon.app.chat.ChatController
import com.horizon.app.chat.ChatGateway
import com.horizon.app.chat.GatewayConnection
import com.horizon.app.chat.accessRejectionCode
import com.horizon.app.seam.SeamReceiver
import com.horizon.core.network.AuthorizingPostTransport
import com.horizon.core.network.AuthorizingTransport
import com.horizon.core.network.ConnectionFailureClassifier
import com.horizon.core.network.ConnectionMonitor
import com.horizon.core.network.ConnectionTestResult
import com.horizon.core.network.GatewayClient
import com.horizon.core.network.GatewayLockedException
import com.horizon.core.network.GatewayMessagePoster
import com.horizon.core.network.HostValidation
import com.horizon.core.network.HostValidator
import com.horizon.core.network.JdkGatewayTransport
import com.horizon.core.network.ProbeOutcome
import com.horizon.core.network.ProbeSample
import com.horizon.core.session.CredentialVault
import com.horizon.core.session.DeviceRole
import com.horizon.core.session.DeviceRoleProvider
import com.horizon.core.session.MeshAccessController
import com.horizon.core.session.PendingItemRegistry
import com.horizon.core.session.SessionController
import com.horizon.core.session.SessionControllerOwner
import com.horizon.core.session.SessionState
import com.horizon.core.session.StoredCredential
import com.horizon.core.storage.AndroidKeystoreCipher
import com.horizon.core.storage.CredentialStore
import com.horizon.core.storage.MeshConsentStore
import com.horizon.core.storage.outbox.OfflineQueueCoordinator
import com.horizon.core.storage.outbox.SqlCipherOutboxStore
import com.horizon.feature.lock.AuthController
import com.horizon.feature.lock.AuthControllerOwner
import com.horizon.feature.lock.AuthState
import com.horizon.feature.lock.ColdStartKeyguardSnapshot
import com.horizon.feature.onboarding.SetupOwner
import com.horizon.feature.settings.SettingsOwner
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.URI
import java.util.concurrent.TimeUnit

@Suppress("TooManyFunctions")
class HorizonApp :
    Application(),
    AuthControllerOwner,
    SessionControllerOwner,
    SetupOwner,
    SettingsOwner {
    override val authController: AuthController = AuthController()

    private val applicationScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val pendingNotifier by lazy { PendingNotifier(this) }
    internal val pendingFeed by lazy { PendingFeed(pendingNotifier, PendingFollowUp(this, pendingNotifier)) }
    private val pairedProbeLock = Mutex()
    private var foreground = false

    /** Active interactive items for F02 to render on recovery (S08 #16, R-006). */
    val pendingItems = PendingItemRegistry()

    /** Live gateway status and silent reconnect for the paired shell (S06 #14 and S08 #16). */
    val connectionMonitor: ConnectionMonitor by lazy {
        ConnectionMonitor(
            probe = ::samplePairedGateway,
            scope = applicationScope,
            onInitialConnected = { applicationScope.launch { offlineQueue.flush() } },
        )
    }

    /**
     * Raw client used ONLY by [verifyConnection]: it probes candidate credentials that are
     * not in the vault yet, so the token is passed explicitly.
     */
    private val setupProbeClient by lazy {
        GatewayClient(JdkGatewayTransport(openConnection = gatewayConnection::open))
    }

    /**
     * Steady-state authenticated pipeline. Every request is stamped with the vault-backed
     * bearer by [AuthorizingTransport]. The transport records any access rejection
     * before the session clears the bearer and stops further authenticated traffic.
     */
    private val pairedGatewayClient by lazy {
        GatewayClient(
            AuthorizingTransport(
                gatewayTransport,
                sessionController::bearerOrNull,
                {},
            ),
        )
    }

    private val gatewayConnection by lazy { GatewayConnection(this) }
    private val gatewayTransport by lazy {
        JdkGatewayTransport(openConnection = gatewayConnection::open) { connection, headers ->
            val token = headers["Authorization"]?.removePrefix("Bearer ") ?: return@JdkGatewayTransport
            val url = connection.url
            val baseUrl = "${url.protocol}://${url.authority}"
            rejectAccess(baseUrl, token, accessRejectionCode(connection))
        }
    }

    internal val seamChat = MutableStateFlow<String?>(null)
    internal val pendingLink = MutableStateFlow<PendingLink?>(null)
    internal val playground = MutableStateFlow<JSONObject?>(null)
    private val seamPreferences by lazy { getSharedPreferences("internal_navigation", MODE_PRIVATE) }

    private val identityPreferences by lazy { getSharedPreferences("gateway_identity", MODE_PRIVATE) }
    private val pairingLock = Mutex()
    private val identityLock = Any()
    internal val accessRejection by lazy {
        MutableStateFlow(identityPreferences.getString("access_rejection", null))
    }
    internal val identity by lazy {
        MutableStateFlow(
            identityPreferences.getString("person_id", null)?.let { personId ->
                GatewayIdentity(personId, identityPreferences.getString("role", "").orEmpty())
            },
        )
    }

    private fun rejectAccess(
        baseUrl: String,
        token: String,
        code: String?,
    ) {
        synchronized(identityLock) {
            if (sessionController.bearerOrNull() != token || pairedBaseUrl() != baseUrl) return
            val reason =
                when (code) {
                    "device_revoked" -> "Device revoked — reconnect or contact the administrator. Access revoked."
                    "access_revoked" -> "Access revoked — contact the administrator."
                    "host_locked_out" -> "Access locked out — owner re-pairing required at the Mac."
                    else -> null
                }
            if (reason != null) {
                identityPreferences.edit().putString("access_rejection", reason).commit()
                accessRejection.value = reason
            }
            playground.value = null
            sessionController.onUnauthorized()
        }
    }

    private fun pairedChatGateway(
        bearer: String? = sessionController.bearerOrNull(),
        baseUrl: String? = pairedBaseUrl(),
    ): ChatGateway? {
        if (baseUrl == null || bearer == null) return null
        return ChatGateway(baseUrl, gatewayConnection, {
            bearer.takeIf { sessionController.bearerOrNull() == it && pairedBaseUrl() == baseUrl }
        }) { rejected, code -> rejectAccess(baseUrl, rejected, code) }
    }

    internal suspend fun fireFollowUp(pid: String): Boolean =
        withContext(Dispatchers.Main.immediate) {
            val session = sessionController.state.first { it != SessionState.UNKNOWN }
            if (session != SessionState.PAIRED) return@withContext true
            val gateway = pairedChatGateway() ?: return@withContext true
            pendingFeed.fire(gateway, pid)
        }

    internal fun chatController(scope: CoroutineScope): ChatController? {
        val bearer = sessionController.bearerOrNull()
        val baseUrl = pairedBaseUrl()
        if (bearer == null || baseUrl == null) return null
        return pairedChatGateway(bearer, baseUrl)?.let { ChatController(it, ChatCache(this, baseUrl, bearer), scope) }
    }

    override suspend fun saveCredential(credential: StoredCredential): Boolean =
        withContext(Dispatchers.IO) {
            pairingLock.withLock {
                val target =
                    HostValidator.validate("${credential.host}:${credential.port}") as? HostValidation.Valid
                        ?: return@withLock false
                val candidate =
                    runCatching { verifyIdentity(target.baseUrl, credential.bearer) }.getOrNull()
                        ?: return@withLock false
                synchronized(identityLock) { saveIdentity(credential, candidate) }
            }
        }

    private suspend fun verifyIdentity(
        baseUrl: String,
        token: String,
    ): GatewayIdentity {
        val response = ChatGateway(baseUrl, gatewayConnection, { token }) { _, _ -> }.request("/v1/identity/me")
        val candidate = GatewayIdentity(response.getString("personId"), response.getString("role"))
        require(candidate.personId.isNotBlank() && candidate.role in setOf("OWNER", "SECONDARY"))
        return candidate
    }

    private fun saveIdentity(
        credential: StoredCredential,
        candidate: GatewayIdentity,
    ): Boolean {
        val existingPerson = identity.value?.personId
        val unlocked = authController.state.value == AuthState.UNLOCKED
        val samePerson = existingPerson == null || existingPerson == candidate.personId
        if (!unlocked || !samePerson || !sessionController.markPaired(credential)) {
            return false
        }
        identityPreferences.edit().putString("person_id", candidate.personId)
            .putString("role", candidate.role).remove("access_rejection").commit()
        identity.value = candidate
        accessRejection.value = null
        playground.value = null
        return true
    }

    internal suspend fun pairFromSeam(
        baseUrl: String,
        token: String,
    ) {
        if (!BuildConfig.SEAM_ENABLED || token.isBlank()) return
        val credential = runCatching { seamCredential(baseUrl, token) }.getOrNull() ?: return
        val target = if (saveCredential(credential)) pairedBaseUrl() else null
        if (target != null) {
            withContext(Dispatchers.IO) {
                seamPreferences.edit().putString("gateway", target).commit()
                seamChat.value = target
            }
        }
    }

    private fun seamCredential(
        baseUrl: String,
        token: String,
    ): StoredCredential {
        val uri = URI(baseUrl)
        require(uri.scheme == "https" && uri.userInfo == null && uri.query == null && uri.fragment == null)
        require(uri.path in setOf("", "/"))
        return StoredCredential(requireNotNull(uri.host), if (uri.port == -1) HTTPS_PORT else uri.port, token)
    }

    internal fun showPlayground(payload: String) {
        val owner = identity.value?.role == "OWNER"
        if (!BuildConfig.SEAM_ENABLED || payload.length > MAX_PLAYGROUND_PAYLOAD || !owner) return
        if (authController.state.value == AuthState.UNLOCKED && sessionController.state.value == SessionState.PAIRED) {
            playground.value = runCatching { JSONObject(payload) }.getOrNull()
        }
    }

    internal fun isSeamChat(baseUrl: String?): Boolean {
        val pairedUrl = pairedBaseUrl()
        return BuildConfig.SEAM_ENABLED && pairedUrl != null && pairedUrl == baseUrl
    }

    private val keystoreCipher by lazy { AndroidKeystoreCipher() }

    /** Persistent offline input queue (Step 3.2:2 / Batch B002, R-007). */
    val offlineQueue: OfflineQueueCoordinator by lazy {
        val transport =
            AuthorizingPostTransport(
                gatewayTransport,
                sessionController::bearerOrNull,
                {},
            )
        OfflineQueueCoordinator(
            SqlCipherOutboxStore(this, keystoreCipher),
            GatewayMessagePoster(transport) {
                if (sessionController.bearerOrNull() == null) throw GatewayLockedException()
                checkNotNull(pairedBaseUrl()) { NO_HOST_DETAIL }
            },
            applicationScope,
        )
    }

    /** Consent for the current owner-only pairing flow (Step 3.2:2 / Batch B002, R-008). */
    override val meshAccessController: MeshAccessController by lazy {
        MeshAccessController(
            MeshConsentStore(this, keystoreCipher),
            DeviceRoleProvider {
                if (identity.value?.role == "OWNER") DeviceRole.OWNER else DeviceRole.SECONDARY
            },
            applicationScope,
        )
    }

    private val credentialStore: CredentialStore by lazy {
        CredentialStore.forContext(this, keystoreCipher)
    }

    override val sessionController: SessionController by lazy { SessionController(credentialStore) }

    override val vault: CredentialVault get() = credentialStore

    override fun onCreate() {
        super.onCreate()
        ColdStartKeyguardSnapshot.setEventSink { message -> Log.d(ColdStartKeyguardSnapshot.LOG_TAG, message) }
        runCatching {
            getSystemService(KeyguardManager::class.java)?.let { keyguard ->
                ColdStartKeyguardSnapshot.record(
                    locked = keyguard.isKeyguardLocked,
                    secure = keyguard.isKeyguardSecure,
                    sampledAtMillis = SystemClock.elapsedRealtime(),
                )
            }
        }
        offlineQueue.start(connectionMonitor.recoveries)
        observeConnection()
        pendingNotifier.createChannel()
        applicationScope.launch(Dispatchers.Main.immediate) {
            sessionController.state.collectLatest { state ->
                if (state == SessionState.PAIRED) {
                    pairedChatGateway()?.let { pendingFeed.collect(it) }
                } else if (state != SessionState.UNKNOWN) {
                    pendingFeed.clear()
                }
            }
        }
        applicationScope.launch { sessionController.restore() }
        if (BuildConfig.SEAM_ENABLED) {
            seamChat.value = seamPreferences.getString("gateway", null)
            val filter =
                IntentFilter(SeamReceiver.ACTION_AUTH).apply {
                    addAction(SeamReceiver.ACTION_PAIR)
                    addAction(SeamReceiver.ACTION_PLAYGROUND)
                }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                registerReceiver(SeamReceiver(), filter, Context.RECEIVER_EXPORTED)
            } else {
                @Suppress("UnspecifiedRegisterReceiverFlag")
                registerReceiver(SeamReceiver(), filter)
            }
        }
    }

    /** Recovery snapshots active items here. F02 will render the resurfaced items. */
    private fun observeConnection() {
        applicationScope.launch(start = CoroutineStart.UNDISPATCHED) {
            connectionMonitor.recoveries.collect { pendingItems.resurface() }
        }
        ProcessLifecycleOwner.get().lifecycle.addObserver(
            object : DefaultLifecycleObserver {
                override fun onStart(owner: LifecycleOwner) {
                    foreground = true
                    updateMonitor()
                }

                override fun onStop(owner: LifecycleOwner) {
                    foreground = false
                    updateMonitor()
                }
            },
        )
        applicationScope.launch {
            sessionController.state.collect {
                withContext(Dispatchers.Main.immediate) { updateMonitor() }
            }
        }
    }

    private fun updateMonitor() {
        if (foreground && sessionController.state.value == SessionState.PAIRED) {
            connectionMonitor.start()
        } else {
            connectionMonitor.stop()
        }
    }

    /** Classifies one probe of the stored gateway for Settings (S07 #15, R-005). */
    override suspend fun runConnectionTest(): ConnectionTestResult {
        val sample = samplePairedGateway()
        return ConnectionTestResult(ConnectionFailureClassifier.classify(sample.outcome, sample.latencyMillis))
    }

    private suspend fun samplePairedGateway(): ProbeSample =
        pairedProbeLock.withLock {
            val startNanos = System.nanoTime()
            val outcome = pingPairedGateway()
            ProbeSample(outcome, TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - startNanos))
        }

    /** Advisory probe of `/v1/health`; the outcome never gates saving. */
    override suspend fun verifyConnection(
        host: String,
        token: String,
    ): ProbeOutcome =
        when (val validated = HostValidator.validate(host)) {
            is HostValidation.Valid -> setupProbeClient.probeHealth(validated.baseUrl, token)
            is HostValidation.Invalid -> ProbeOutcome.Unreachable(validated.reason)
        }

    /**
     * Authenticated steady-state probe of the paired gateway (bearer from the vault via
     * [AuthorizingTransport]). The request and 401 invalidation run on IO, and the
     * invalidation completes before the 401 outcome returns.
     * Unknown or invalid host yields [ProbeOutcome.Unreachable].
     */
    suspend fun pingPairedGateway(): ProbeOutcome {
        val baseUrl = pairedBaseUrl() ?: return ProbeOutcome.Unreachable(NO_HOST_DETAIL)
        return withContext(Dispatchers.IO) { pairedGatewayClient.probePairedGateway(baseUrl) }
    }

    private fun pairedBaseUrl(): String? {
        val host = sessionController.knownHostOrNull() ?: return null
        val target = sessionController.knownPort()?.let { "$host:$it" } ?: host
        return (HostValidator.validate(target) as? HostValidation.Valid)?.baseUrl
    }

    private companion object {
        const val HTTPS_PORT = 443
        const val MAX_PLAYGROUND_PAYLOAD = 128 * 1024
        const val NO_HOST_DETAIL = "No gateway address"
    }
}

internal data class GatewayIdentity(val personId: String, val role: String)

internal data class PendingLink(val target: PendingTarget, val authRejections: Int)
