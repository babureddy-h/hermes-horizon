package com.horizon.core.network

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Job
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlin.random.Random

/** Waits between consecutive probes (S06 #14, R-004). */
fun interface ProbePacer {
    suspend fun await(millis: Long)
}

/** Runs the paced health check and silent reconnect loop (S06 #14 and S08 #16, R-004/R-006). */
class ConnectionMonitor(
    private val probe: suspend () -> ProbeSample,
    private val scope: CoroutineScope,
    private val pacer: ProbePacer = ProbePacer { delay(it) },
    private val backoff: BackoffPolicy = BackoffPolicy(),
    private val random: Random = Random.Default,
    private val onInitialConnected: () -> Unit = {},
) {
    private val mutableStatus = MutableStateFlow(ConnectionStatus.UNKNOWN)
    private val mutableLastFailure = MutableStateFlow<ConnectionFailureReport?>(null)
    private val mutableRecoveries = MutableSharedFlow<Unit>(extraBufferCapacity = 1)
    val status: StateFlow<ConnectionStatus> = mutableStatus.asStateFlow()
    val lastFailure: StateFlow<ConnectionFailureReport?> = mutableLastFailure.asStateFlow()
    val recoveries: SharedFlow<Unit> = mutableRecoveries.asSharedFlow()

    private val lifecycleLock = Any()
    private val probeLock = Mutex()
    private var generation = 0L
    private var job: Job? = null

    fun start() {
        val next =
            synchronized(lifecycleLock) {
                if (job?.isCompleted == false) return
                val currentGeneration = ++generation
                val nextJob = scope.launch(start = CoroutineStart.LAZY) { runLoop(currentGeneration) }
                job = nextJob
                mutableLastFailure.value = null
                mutableStatus.value = ConnectionStatus.UNKNOWN
                nextJob
            }
        next.start()
    }

    fun stop() {
        val previous =
            synchronized(lifecycleLock) {
                generation++
                job.also { job = null }
            }
        previous?.cancel()
    }

    private suspend fun runLoop(currentGeneration: Long) {
        val machine = DebouncedConnectionMachine()
        var offlineAttempts = 0
        while (currentCoroutineContext().isActive) {
            // A cancelled blocking probe may still be finishing when the monitor restarts.
            val sample =
                probeLock.withLock {
                    synchronized(lifecycleLock) {
                        if (currentGeneration != generation) return
                    }
                    probe()
                }
            val quality = sample.quality()
            val previous = machine.status
            val update = machine.onSample(sample)
            if (!publish(sample, quality, update.status, currentGeneration)) return
            if (previous == ConnectionStatus.UNKNOWN && update.status == ConnectionStatus.CONNECTED) {
                onInitialConnected()
            }
            if (update.recovered) mutableRecoveries.emit(Unit)
            if (quality == ProbeQuality.GOOD) offlineAttempts = 0
            val paused = quality == ProbeQuality.PAUSE
            if (update.status == ConnectionStatus.OFFLINE && !paused) {
                offlineAttempts = (offlineAttempts + 1).coerceAtMost(MAX_ATTEMPTS)
            }
            pacer.await(nextDelay(update.status, paused, offlineAttempts))
        }
    }

    private fun publish(
        sample: ProbeSample,
        quality: ProbeQuality,
        status: ConnectionStatus,
        currentGeneration: Long,
    ): Boolean =
        synchronized(lifecycleLock) {
            if (currentGeneration != generation) return false
            if (quality != ProbeQuality.PAUSE) {
                mutableLastFailure.value = ConnectionFailureClassifier.classify(sample.outcome, sample.latencyMillis)
            }
            if (currentGeneration == generation) mutableStatus.value = status
            currentGeneration == generation
        }

    private fun nextDelay(
        status: ConnectionStatus,
        paused: Boolean,
        offlineAttempts: Int,
    ): Long {
        if (paused) return DEGRADED_MILLIS
        return when (status) {
            ConnectionStatus.CONNECTED -> HEALTHY_MILLIS
            ConnectionStatus.DEGRADED -> DEGRADED_MILLIS
            ConnectionStatus.OFFLINE -> backoff.withJitter(backoff.delayForAttempt(offlineAttempts), random)
            ConnectionStatus.UNKNOWN -> UNKNOWN_MILLIS
        }
    }

    private companion object {
        const val HEALTHY_MILLIS = 15_000L
        const val DEGRADED_MILLIS = 5_000L
        const val UNKNOWN_MILLIS = 1_000L
        const val MAX_ATTEMPTS = Int.MAX_VALUE - 1
    }
}
