package com.horizon.app

import android.app.Application
import android.content.Context
import android.content.IntentFilter
import android.os.Build
import com.horizon.app.seam.SeamReceiver
import com.horizon.feature.lock.AuthController
import com.horizon.feature.lock.AuthControllerOwner

class HorizonApp :
    Application(),
    AuthControllerOwner {
    override val authController: AuthController = AuthController()

    override fun onCreate() {
        super.onCreate()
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
