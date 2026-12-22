package com.horizon.core.network

import com.horizon.core.network.ConnectionStatus.CONNECTED
import com.horizon.core.network.ConnectionStatus.DEGRADED
import com.horizon.core.network.ConnectionStatus.OFFLINE
import com.horizon.core.network.ConnectionStatus.UNKNOWN
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlin.random.Random
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

class ConnectionMonitorTest {
    @Test
    fun healthyStartUsesNormalPacingAndDoesNotEmitRecovery() {
        val script = Harness(listOf(GOOD))
        assertEquals(UNKNOWN, script.monitor.status.value)
        script.run()
        assertEquals(listOf(CONNECTED to 15_000L), script.waits)
        assertEquals(0, script.recoveries)
        assertNull(script.monitor.lastFailure.value)
    }

    @Test
    fun aBlipRecoversOnceWithoutGoingOffline() {
        val script = Harness(listOf(GOOD, FAILURE, GOOD, GOOD, GOOD))
        script.run()
        assertEquals(listOf(CONNECTED, DEGRADED, DEGRADED, CONNECTED, CONNECTED), script.waits.map { it.first })
        assertEquals(listOf(15_000L, 5_000, 5_000, 15_000, 15_000), script.waits.map { it.second })
        assertEquals(1, script.recoveries)
    }

    @Test
    fun sustainedLossUsesCappedBackoffAndGoodSampleResetsCounter() {
        val samples = listOf(GOOD) + List(8) { FAILURE } + listOf(GOOD, FAILURE, GOOD, GOOD)
        val script = Harness(samples)
        script.run()

        val offline = script.waits.filter { it.first == OFFLINE }.map { it.second }
        val bases = listOf(1_000L, 2_000, 4_000, 8_000, 16_000, 30_000, 30_000, 1_000, 2_000, 1_000)
        val random = Random(SEED)
        assertEquals(bases.map { BackoffPolicy().withJitter(it, random) }, offline)
        assertEquals(CONNECTED, script.waits.last().first)
        assertEquals(1, script.recoveries)
    }

    @Test
    fun haltedSampleKeepsLastFailureAndUsesPausedPacing() {
        val script = Harness(listOf(FAILURE, HALTED))
        script.run()
        assertEquals(OFFLINE to 5_000L, script.waits.last())
        assertEquals(FailureCategory.GENERIC, script.monitor.lastFailure.value?.category)
    }

    @Test
    fun startIsIdempotentAndStopCancelsBeforeRestartFromUnknown() {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Unconfined)
        var cancelled = 0
        val statesAtProbe = mutableListOf<ConnectionStatus>()
        lateinit var monitor: ConnectionMonitor
        monitor =
            ConnectionMonitor(
                probe = {
                    statesAtProbe += monitor.status.value
                    GOOD
                },
                scope = scope,
                pacer =
                    ProbePacer {
                        try {
                            awaitCancellation()
                        } finally {
                            cancelled++
                        }
                    },
            )
        try {
            monitor.start()
            monitor.start()
            assertEquals(listOf(UNKNOWN), statesAtProbe)
            assertEquals(CONNECTED, monitor.status.value)
            monitor.stop()
            monitor.stop()
            assertEquals(1, cancelled)
            monitor.start()
            assertEquals(listOf(UNKNOWN, UNKNOWN), statesAtProbe)
        } finally {
            scope.cancel()
        }
    }

    @Test
    fun restartWaitsForTheStoppedProbeAndIgnoresItsResult() {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Unconfined)
        val release = CompletableDeferred<Unit>()
        var calls = 0
        val monitor =
            ConnectionMonitor(
                probe = {
                    if (++calls == 1) {
                        withContext(NonCancellable) { release.await() }
                        FAILURE
                    } else {
                        GOOD
                    }
                },
                scope = scope,
                pacer = ProbePacer { awaitCancellation() },
            )
        try {
            monitor.start()
            monitor.stop()
            monitor.start()
            assertEquals(1, calls)
            assertEquals(UNKNOWN, monitor.status.value)
            release.complete(Unit)
            assertEquals(2, calls)
            assertEquals(CONNECTED, monitor.status.value)
            assertNull(monitor.lastFailure.value)
        } finally {
            release.complete(Unit)
            scope.cancel()
        }
    }

    private class ScriptFinished : RuntimeException()

    private class Harness(samples: List<ProbeSample>) {
        private val queue = ArrayDeque(samples)
        private val calls = mutableListOf<String>()
        private var finished = false
        private val handler =
            CoroutineExceptionHandler { _, failure ->
                if (failure !is ScriptFinished) throw failure
                finished = true
            }
        private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Unconfined + handler)
        val waits = mutableListOf<Pair<ConnectionStatus, Long>>()
        var recoveries = 0
            private set
        val monitor: ConnectionMonitor =
            ConnectionMonitor(
                probe = {
                    calls += "probe"
                    queue.removeFirstOrNull() ?: HALTED
                },
                scope = scope,
                pacer = ProbePacer(::pace),
                random = Random(SEED),
            )

        private fun pace(millis: Long) {
            calls += "pace"
            waits += monitor.status.value to millis
            if (queue.isEmpty()) throw ScriptFinished()
        }

        fun run() {
            try {
                scope.launch { monitor.recoveries.collect { recoveries++ } }
                monitor.start()
                assertTrue(finished)
                assertEquals(List(waits.size) { listOf("probe", "pace") }.flatten(), calls)
            } finally {
                scope.cancel()
            }
        }
    }

    private companion object {
        const val SEED = 123
        val GOOD = ProbeSample(ProbeOutcome.Connected, 0)
        val FAILURE = ProbeSample(ProbeOutcome.Unreachable("Network error"), 0)
        val HALTED = ProbeSample(ProbeOutcome.TrafficHalted, 0)
    }
}
