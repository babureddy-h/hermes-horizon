package com.horizon.app

import android.app.Application
import android.content.Context
import android.content.IntentFilter
import android.os.Build
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.ProcessLifecycleOwner
import com.horizon.app.seam.SeamReceiver
import com.horizon.core.network.AuthorizingTransport
import com.horizon.core.network.ConnectionFailureClassifier
import com.horizon.core.network.ConnectionMonitor
import com.horizon.core.network.ConnectionTestResult
import com.horizon.core.network.GatewayClient
import com.horizon.core.network.HostValidation
import com.horizon.core.network.HostValidator
import com.horizon.core.network.JdkGatewayTransport
import com.horizon.core.network.ProbeOutcome
import com.horizon.core.network.ProbeSample
import com.horizon.core.session.CredentialVault
import com.horizon.core.session.PendingItemRegistry
import com.horizon.core.session.SessionController
import com.horizon.core.session.SessionControllerOwner
import com.horizon.core.session.SessionState
import com.horizon.core.storage.AndroidKeystoreCipher
import com.horizon.core.storage.CredentialStore
import com.horizon.feature.lock.AuthController
import com.horizon.feature.lock.AuthControllerOwner
import com.horizon.feature.onboarding.SetupOwner
import com.horizon.feature.settings.SettingsOwner
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.util.concurrent.TimeUnit

class HorizonApp :
    Application(),
    AuthControllerOwner,
    SessionControllerOwner,
    SetupOwner,
    SettingsOwner {
    override val authController: AuthController = AuthController()

    private val applicationScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val pairedProbeLock = Mutex()
    private var foreground = false

    /** Active interactive items for F02 to render on recovery (S08 #16, R-006). */
    val pendingItems = PendingItemRegistry()

    /** Live gateway status and silent reconnect for the paired shell (S06 #14 and S08 #16). */
    val connectionMonitor: ConnectionMonitor by lazy {
        ConnectionMonitor(probe = ::samplePairedGateway, scope = applicationScope)
    }

    /**
     * Raw client used ONLY by [verifyConnection]: it probes candidate credentials that are
     * not in the vault yet, so the token is passed explicitly.
     */
    private val setupProbeClient = GatewayClient(JdkGatewayTransport())

    /**
     * Steady-state authenticated pipeline. Every request is stamped with the vault-backed
     * bearer by [AuthorizingTransport]. On HTTP 401 the session is locked out:
     * [SessionController.onUnauthorized] drops the bearer and clears the vault, so
     * `bearerOrNull()` is null afterwards and the transport refuses ALL further requests
     * with zero network I/O until re-pairing ([SessionController.markPaired]) succeeds,
     * at which point traffic resumes naturally.
     */
    private val pairedGatewayClient by lazy {
        GatewayClient(
            AuthorizingTransport(
                JdkGatewayTransport(),
                sessionController::bearerOrNull,
                sessionController::onUnauthorized,
            ),
        )
    }

    private val credentialStore: CredentialStore by lazy {
        CredentialStore.forContext(this, AndroidKeystoreCipher())
    }

    override val sessionController: SessionController by lazy { SessionController(credentialStore) }

    override val vault: CredentialVault get() = credentialStore

    override fun onCreate() {
        super.onCreate()
        observeConnection()
        applicationScope.launch { sessionController.restore() }
        if (BuildConfig.SEAM_ENABLED) {
            val filter = IntentFilter(SeamReceiver.ACTION_AUTH)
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
        val host = sessionController.knownHostOrNull() ?: return ProbeOutcome.Unreachable(NO_HOST_DETAIL)
        val target = sessionController.knownPort()?.let { "$host:$it" } ?: host
        return when (val validated = HostValidator.validate(target)) {
            is HostValidation.Valid ->
                withContext(Dispatchers.IO) { pairedGatewayClient.probePairedGateway(validated.baseUrl) }
            is HostValidation.Invalid -> ProbeOutcome.Unreachable(NO_HOST_DETAIL)
        }
    }

    private companion object {
        const val NO_HOST_DETAIL = "No gateway address"
    }
}
