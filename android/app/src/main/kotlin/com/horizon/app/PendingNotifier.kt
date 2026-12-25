package com.horizon.app

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat

internal const val PENDING_ENTRY = "com.horizon.app.PendingNotificationEntry"

internal data class PendingTarget(val conversationId: String, val promptId: String) {
    fun uri(): Uri =
        Uri.Builder()
            .scheme("horizon")
            .authority("pending")
            .appendQueryParameter("cid", conversationId)
            .appendQueryParameter("pid", promptId)
            .build()
}

internal fun pendingText(count: Int): String {
    return if (count == 1) "You have 1 pending item" else "You have $count pending items"
}

internal class PendingNotifier(private val context: Context) {
    fun createChannel() {
        val manager = context.getSystemService(NotificationManager::class.java)
        val channel = NotificationChannel(CHANNEL, "Pending items", NotificationManager.IMPORTANCE_DEFAULT)
        manager.createNotificationChannel(channel)
    }

    fun needsPermission(): Boolean =
        Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(
                context,
                Manifest.permission.POST_NOTIFICATIONS,
            ) != PackageManager.PERMISSION_GRANTED

    fun show(
        count: Int,
        target: PendingTarget?,
    ) {
        val manager = NotificationManagerCompat.from(context)
        if (count == 0 || target == null) {
            manager.cancel(ID)
        } else if (!needsPermission()) {
            val intent =
                Intent(Intent.ACTION_VIEW)
                    .setComponent(ComponentName(context, PENDING_ENTRY))
                    .setData(target.uri())
                    .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            val link = PendingIntent.getActivity(context, ID, intent, PendingIntent.FLAG_IMMUTABLE)
            val notification =
                NotificationCompat.Builder(context, CHANNEL)
                    .setSmallIcon(android.R.drawable.ic_dialog_info)
                    .setContentTitle("Horizon")
                    .setContentText(pendingText(count))
                    .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
                    .setContentIntent(link)
                    .build()
            manager.notify(ID, notification)
        }
    }

    private companion object {
        const val CHANNEL = "horizon_pending"
        const val ID = 1001
    }
}
