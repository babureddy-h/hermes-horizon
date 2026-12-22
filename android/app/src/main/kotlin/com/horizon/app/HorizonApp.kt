package com.horizon.app

import android.app.Application
import android.app.KeyguardManager
import android.content.Context
import android.content.IntentFilter
import android.os.Build
import android.os.SystemClock
import android.util.Log
import com.horizon.app.seam.SeamReceiver
import com.horizon.feature.lock.AuthController
import com.horizon.feature.lock.AuthControllerOwner
import com.horizon.feature.lock.ColdStartKeyguardSnapshot

class HorizonApp :
    Application(),
    AuthControllerOwner {
    override val authController: AuthController = AuthController()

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
}
