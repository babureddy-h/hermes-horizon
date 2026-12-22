package com.horizon.app

import android.app.Application
import android.content.Context
import android.content.IntentFilter
import android.os.Build
import com.horizon.app.seam.SeamReceiver
import com.horizon.core.network.GatewayClient
import com.horizon.core.network.HostValidation
import com.horizon.core.network.HostValidator
import com.horizon.core.network.JdkGatewayTransport
import com.horizon.core.network.ProbeOutcome
import com.horizon.core.session.CredentialVault
import com.horizon.core.session.SessionController
import com.horizon.core.session.SessionControllerOwner
import com.horizon.core.storage.AndroidKeystoreCipher
import com.horizon.core.storage.CredentialStore
import com.horizon.feature.lock.AuthController
import com.horizon.feature.lock.AuthControllerOwner
import com.horizon.feature.onboarding.SetupOwner
import com.horizon.feature.settings.SettingsOwner
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

class HorizonApp :
    Application(),
    AuthControllerOwner,
    SessionControllerOwner,
    SetupOwner,
    SettingsOwner {
    override val authController: AuthController = AuthController()

    private val applicationScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    private val gatewayClient = GatewayClient(JdkGatewayTransport())

    private val credentialStore: CredentialStore by lazy {
        CredentialStore.forContext(this, AndroidKeystoreCipher())
    }

    override val sessionController: SessionController by lazy { SessionController(credentialStore) }

    override val vault: CredentialVault get() = credentialStore

    override fun onCreate() {
        super.onCreate()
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

    /** Advisory probe of `/v1/health`; the outcome never gates saving. */
    override suspend fun verifyConnection(
        host: String,
        token: String,
    ): ProbeOutcome =
        when (val validated = HostValidator.validate(host)) {
            is HostValidation.Valid -> gatewayClient.probeHealth(validated.baseUrl, token)
            is HostValidation.Invalid -> ProbeOutcome.Unreachable(validated.reason)
        }
}
