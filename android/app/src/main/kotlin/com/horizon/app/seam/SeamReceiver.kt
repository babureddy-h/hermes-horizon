package com.horizon.app.seam

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import com.horizon.app.BuildConfig
import com.horizon.app.HorizonApp
import com.horizon.feature.lock.AuthControllerOwner
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch

class SeamReceiver : BroadcastReceiver() {
    override fun onReceive(
        context: Context?,
        intent: Intent?,
    ) {
        if (!BuildConfig.SEAM_ENABLED || intent == null) return
        val owner = context?.applicationContext
        when (intent.action) {
            ACTION_AUTH ->
                intent.getStringExtra(EXTRA_RESULT)?.let {
                    (owner as? AuthControllerOwner)?.authController?.applySeamResult(it)
                }
            ACTION_PAIR -> (owner as? HorizonApp)?.let { pair(it, intent) }
            ACTION_PLAYGROUND ->
                intent.getStringExtra("payload")?.let {
                    (owner as? HorizonApp)?.showPlayground(it)
                }
        }
    }

    private fun pair(
        app: HorizonApp,
        intent: Intent,
    ) {
        val baseUrl = intent.getStringExtra("baseUrl")
        val bearer = intent.getStringExtra("token")
        if (baseUrl == null || bearer == null) return
        val pending = goAsync()
        CoroutineScope(Dispatchers.IO).launch {
            try {
                app.pairFromSeam(baseUrl, bearer)
            } finally {
                pending.finish()
            }
        }
    }

    companion object {
        const val ACTION_AUTH = "com.horizon.app.seam.AUTH"
        const val ACTION_PAIR = "com.horizon.app.seam.PAIR"
        const val ACTION_PLAYGROUND = "com.horizon.app.seam.PLAYGROUND"
        const val EXTRA_RESULT = "result"
    }
}
