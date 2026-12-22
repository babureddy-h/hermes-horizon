package com.horizon.feature.lock

/**
 * Bounded re-evaluation policy for cold-start device-credential convergence (D-001 r5c).
 * Every recheck passes through the full convergence gate.
 */
internal object KeyguardStaleRecheckPolicy {
    /** Maximum number of delayed re-evaluations per convergence episode. */
    const val MAX_RECHECKS = 3

    private const val FIRST_RECHECK_INTERVAL_MS = 1_500L
    private const val SECOND_RECHECK_INTERVAL_MS = 1_300L
    private const val THIRD_RECHECK_INTERVAL_MS = 2_700L

    // Cumulative delays from the first suppression are 1.5 s, 2.8 s, and 5.5 s.
    private val RECHECK_INTERVAL_MS =
        longArrayOf(FIRST_RECHECK_INTERVAL_MS, SECOND_RECHECK_INTERVAL_MS, THIRD_RECHECK_INTERVAL_MS)

    /** Delay in milliseconds for the next recheck, or null when [rechecksUsed] is outside the budget. */
    fun recheckIntervalMs(rechecksUsed: Int): Long? = RECHECK_INTERVAL_MS.getOrNull(rechecksUsed)
}
