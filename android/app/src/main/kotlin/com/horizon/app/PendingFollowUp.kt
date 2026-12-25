package com.horizon.app

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import java.util.concurrent.TimeUnit

internal class PendingFollowUp(
    context: Context,
    private val notifier: PendingNotifier,
) {
    private val prefs = context.getSharedPreferences("pending_notifications", Context.MODE_PRIVATE)
    private val work by lazy { WorkManager.getInstance(context) }

    fun reconcile(state: PendingState) {
        val open = state.items.map { it.target.promptId }.toSet()
        val removed = prefs.getStringSet(OPEN, emptySet()).orEmpty() - open
        val edit =
            prefs.edit()
                .putStringSet(OPEN, open)
                .putInt(COUNT, state.count)
                .putString(OLDEST_CID, state.oldest?.conversationId)
                .putString(OLDEST_PID, state.oldest?.promptId)
                .putInt(INTERVAL, state.interval)
        removed.forEach { edit.remove(fired(it)) }
        edit.apply()

        removed.forEach { work.cancelUniqueWork(workName(it)) }
        for (pid in open) {
            if (!prefs.getBoolean(fired(pid), false)) {
                val request =
                    OneTimeWorkRequestBuilder<PendingFollowUpWorker>()
                        .setInputData(workDataOf(PROMPT_ID to pid))
                        .setInitialDelay(prefs.getInt(INTERVAL, DEFAULT_FOLLOW_UP_SECONDS).toLong(), TimeUnit.SECONDS)
                        .build()
                work.enqueueUniqueWork(workName(pid), ExistingWorkPolicy.KEEP, request)
            }
        }
    }

    fun clear() {
        prefs.getStringSet(OPEN, emptySet()).orEmpty().forEach { work.cancelUniqueWork(workName(it)) }
        prefs.edit().clear().apply()
    }

    fun fire(pid: String): Boolean {
        val count = prefs.getInt(COUNT, 0)
        val open = pid in prefs.getStringSet(OPEN, emptySet()).orEmpty()
        return if (count > 0 && open && !prefs.getBoolean(fired(pid), false)) {
            val cid = prefs.getString(OLDEST_CID, null)
            val oldest = prefs.getString(OLDEST_PID, null)
            if (cid == null || oldest == null) return true
            val counter = "followup_count_$pid"
            val saved = prefs.edit().putBoolean(fired(pid), true).putInt(counter, prefs.getInt(counter, 0) + 1).commit()
            if (saved) notifier.show(count, PendingTarget(cid, oldest))
            saved
        } else {
            true
        }
    }

    private fun fired(pid: String) = "followup_fired_$pid"

    private fun workName(pid: String) = "pending_followup_$pid"

    private companion object {
        const val OPEN = "open_ids"
        const val COUNT = "pending_count"
        const val OLDEST_CID = "oldest_cid"
        const val OLDEST_PID = "oldest_pid"
        const val INTERVAL = "followup_interval_seconds"
    }
}

internal const val DEFAULT_FOLLOW_UP_SECONDS = 180
private const val PROMPT_ID = "prompt_id"

class PendingFollowUpWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val pid = inputData.getString(PROMPT_ID) ?: return Result.failure()
        val app = applicationContext as HorizonApp
        return if (app.fireFollowUp(pid)) Result.success() else Result.retry()
    }
}
