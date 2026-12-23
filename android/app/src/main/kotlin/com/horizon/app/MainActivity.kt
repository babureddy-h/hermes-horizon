package com.horizon.app

import android.os.Bundle
import android.view.WindowManager
import androidx.activity.compose.setContent
import androidx.fragment.app.FragmentActivity
import com.horizon.feature.lock.AuthController
import com.horizon.feature.lock.AuthControllerOwner
import com.horizon.feature.lock.AuthState
import com.horizon.feature.lock.LockGate
import com.horizon.ui.HorizonTheme

class MainActivity : FragmentActivity() {
    private val authController: AuthController by lazy {
        (application as AuthControllerOwner).authController
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        window.setFlags(
            WindowManager.LayoutParams.FLAG_SECURE,
            WindowManager.LayoutParams.FLAG_SECURE,
        )
        super.onCreate(savedInstanceState)
        setContent {
            HorizonTheme {
                LockGate(
                    unlockedContent = {
                        val app = application as HorizonApp
                        SessionHost(app.sessionController, app.connectionMonitor.status, app)
                    },
                )
            }
        }
    }

    override fun onPause() {
        super.onPause()
        (application as HorizonApp).playground.value = null
        if (authController.state.value == AuthState.UNLOCKED) {
            authController.lock()
        }
    }
}
