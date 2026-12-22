package com.horizon.core.network

import com.horizon.core.network.ConnectionStatus.CONNECTED
import com.horizon.core.network.ConnectionStatus.DEGRADED
import com.horizon.core.network.ConnectionStatus.OFFLINE
import com.horizon.core.network.ConnectionStatus.UNKNOWN
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class DebouncedConnectionMachineTest {
    private val machine = DebouncedConnectionMachine()
    private val good = ProbeSample(ProbeOutcome.Connected, 2_000)
    private val slow = good.copy(latencyMillis = 2_001)
    private val unhealthy = ProbeSample(ProbeOutcome.UnexpectedStatus(503), 0)
    private val failed = ProbeSample(ProbeOutcome.Unreachable("Network error"), 0)
    private val unauthorized = ProbeSample(ProbeOutcome.Unauthorized, 0)
    private val halted = ProbeSample(ProbeOutcome.TrafficHalted, 0)

    @Test
    fun firstNonPausedObservationSetsStatusImmediately() {
        val cases = mapOf(good to CONNECTED, slow to DEGRADED, unhealthy to DEGRADED, unauthorized to OFFLINE)
        assertEquals(UNKNOWN, machine.onSample(halted).status)
        cases.forEach { (sample, expected) ->
            machine.reset()
            assertEquals(DebouncedConnectionMachine.Update(expected, false), machine.onSample(sample))
        }
    }

    @Test
    fun anomaliesAndSingleFailuresDegradeAHealthyConnection() {
        listOf(slow, unhealthy, failed).forEach { sample ->
            machine.reset()
            machine.onSample(good)
            assertEquals(DEGRADED, machine.onSample(sample).status)
        }
    }

    @Test
    fun oneFailureNeverMakesAHealthyConnectionOffline() {
        val updates = listOf(good, failed, good, good).map(machine::onSample)
        assertEquals(listOf(CONNECTED, DEGRADED, DEGRADED, CONNECTED), updates.map { it.status })
        assertEquals(listOf(false, false, false, true), updates.map { it.recovered })
    }

    @Test
    fun twoFailuresGoOfflineAndTwoGoodSamplesRecover() {
        machine.onSample(good)
        machine.onSample(failed)
        assertEquals(OFFLINE, machine.onSample(unauthorized).status)
        assertEquals(OFFLINE, machine.onSample(good).status)
        assertEquals(OFFLINE, machine.onSample(unhealthy).status)
        assertEquals(OFFLINE, machine.onSample(good).status)
        assertTrue(machine.onSample(good).recovered)
        assertFalse(machine.onSample(good).recovered)
    }

    @Test
    fun haltedTrafficPreservesBothKindsOfStreak() {
        machine.onSample(good)
        machine.onSample(failed)
        assertEquals(DEGRADED, machine.onSample(halted).status)
        assertEquals(OFFLINE, machine.onSample(failed).status)
        machine.onSample(good)
        assertEquals(OFFLINE, machine.onSample(halted).status)
        assertEquals(CONNECTED, machine.onSample(good).status)
    }
}
