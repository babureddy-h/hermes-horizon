package com.horizon.app

import android.Manifest
import android.content.Intent
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.compose.setContent
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.setValue
import androidx.fragment.app.FragmentActivity
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import com.horizon.feature.lock.AuthController
import com.horizon.feature.lock.AuthControllerOwner
import com.horizon.feature.lock.AuthState
import com.horizon.feature.lock.LockGate
import com.horizon.ui.HorizonTheme
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.launch

class MainActivity : FragmentActivity() {
    private val authController: AuthController by lazy {
        (application as AuthControllerOwner).authController
    }

    private val app get() = application as HorizonApp
    private var requestingNotifications = false
    private var promptRequest by mutableIntStateOf(0)

    override fun onCreate(savedInstanceState: Bundle?) {
        window.setFlags(
            WindowManager.LayoutParams.FLAG_SECURE,
            WindowManager.LayoutParams.FLAG_SECURE,
        )
        super.onCreate(savedInstanceState)
        captureLink(intent)
        lifecycleScope.launch {
            authController.rejections.collect { current ->
                if (app.pendingLink.value?.authRejections != current) app.pendingLink.value = null
            }
        }
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.RESUMED) {
                combine(app.pendingFeed.permissionNeeded, authController.state) { needed, auth ->
                    needed && auth == AuthState.UNLOCKED
                }.collect { eligible ->
                    if (eligible && app.pendingFeed.requestPermission()) {
                        requestingNotifications = true
                        requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), NOTIFICATION_PERMISSION_REQUEST)
                    }
                }
            }
        }
        setContent {
            HorizonTheme {
                LockGate(
                    promptRequest = promptRequest,
                    unlockedContent = {
                        SessionHost(app.sessionController, app.connectionMonitor.status, app)
                    },
                )
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        captureLink(intent)
        setIntent(intent)
    }

    private fun captureLink(intent: Intent) {
        val uri = intent.data ?: return
        if (intent.component?.className != PENDING_ENTRY || intent.action != Intent.ACTION_VIEW ||
            uri.scheme != "horizon" || uri.host != "pending"
        ) {
            return
        }
        val cid = uri.getQueryParameter("cid")?.takeIf { it.isNotBlank() } ?: return
        val pid = uri.getQueryParameter("pid")?.takeIf { it.isNotBlank() } ?: return
        app.pendingLink.value = PendingLink(PendingTarget(cid, pid), authController.rejections.value)
        intent.data = null
        if (authController.state.value == AuthState.LOCKED) promptRequest += 1
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == NOTIFICATION_PERMISSION_REQUEST) {
            requestingNotifications = false
            app.pendingFeed.refreshNotification()
        }
    }

    override fun onPause() {
        super.onPause()
        app.playground.value = null
        if (!requestingNotifications && authController.state.value == AuthState.UNLOCKED) {
            authController.lock()
        }
    }

    override fun onStop() {
        super.onStop()
        if (authController.state.value == AuthState.UNLOCKED) authController.lock()
    }

    private companion object {
        const val NOTIFICATION_PERMISSION_REQUEST = 100
    }
}
