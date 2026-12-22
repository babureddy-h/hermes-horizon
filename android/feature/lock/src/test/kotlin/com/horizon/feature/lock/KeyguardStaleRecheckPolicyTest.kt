package com.horizon.feature.lock

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class KeyguardStaleRecheckPolicyTest {
    @Test
    fun rechecksUseTheExpectedIntervals() {
        assertEquals(1_500L, KeyguardStaleRecheckPolicy.recheckIntervalMs(0))
        assertEquals(1_300L, KeyguardStaleRecheckPolicy.recheckIntervalMs(1))
        assertEquals(2_700L, KeyguardStaleRecheckPolicy.recheckIntervalMs(2))
    }

    @Test
    fun indicesOutsideTheBudgetHaveNoInterval() {
        assertNull(KeyguardStaleRecheckPolicy.recheckIntervalMs(-1))
        assertNull(KeyguardStaleRecheckPolicy.recheckIntervalMs(3))
        assertNull(KeyguardStaleRecheckPolicy.recheckIntervalMs(4))
        assertNull(KeyguardStaleRecheckPolicy.recheckIntervalMs(Int.MAX_VALUE))
    }

    @Test
    fun budgetMatchesTheNumberOfIntervals() {
        val intervals = (0..3).mapNotNull(KeyguardStaleRecheckPolicy::recheckIntervalMs)

        assertEquals(3, KeyguardStaleRecheckPolicy.MAX_RECHECKS)
        assertEquals(KeyguardStaleRecheckPolicy.MAX_RECHECKS, intervals.size)
    }

    @Test
    fun intervalsArePositiveAndInsideTheConvergenceWindow() {
        val windowMillis = DeviceCredentialConvergence.CONVERGENCE_WINDOW_MILLIS
        val intervals =
            (0 until KeyguardStaleRecheckPolicy.MAX_RECHECKS).mapNotNull(KeyguardStaleRecheckPolicy::recheckIntervalMs)

        assertTrue(intervals.all { it in 1L until windowMillis })
    }
}
