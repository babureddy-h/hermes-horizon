package com.horizon.app.seam

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import com.horizon.app.BuildConfig
import com.horizon.feature.lock.AuthControllerOwner

class SeamReceiver : BroadcastReceiver() {
    override fun onReceive(
        context: Context?,
        intent: Intent?,
    ) {
        if (!BuildConfig.SEAM_ENABLED) {
            return
        }
        val owner = context?.applicationContext as? AuthControllerOwner
        val result =
            intent
                ?.takeIf { it.action == ACTION_AUTH }
                ?.getStringExtra(EXTRA_RESULT)
        if (owner != null && result != null) {
            owner.authController.applySeamResult(result)
        }
    }

    companion object {
        const val ACTION_AUTH = "com.horizon.app.seam.AUTH"
        const val EXTRA_RESULT = "result"
    }
}
