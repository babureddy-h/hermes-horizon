package com.horizon.core.network

import kotlin.random.Random
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class BackoffPolicyTest {
    private val policy = BackoffPolicy()

    @Test
    fun exponentialDelaysCapWithoutOverflow() {
        val attempts = listOf(Int.MIN_VALUE, 0, 1, 2, 3, 4, 5, 6, 7, Int.MAX_VALUE)
        val expected = listOf(1_000L, 1_000, 1_000, 2_000, 4_000, 8_000, 16_000, 30_000, 30_000, 30_000)
        assertEquals(expected, attempts.map(policy::delayForAttempt))
    }

    @Test
    fun seededJitterStaysWithinTwentyPercentAndNeverGoesNegative() {
        repeat(50) { seed ->
            val random = Random(seed)
            (1..8).map(policy::delayForAttempt).forEach { base ->
                assertTrue(policy.withJitter(base, random) in (base * 8 / 10)..(base * 12 / 10))
            }
            assertEquals(0L, policy.withJitter(0, random))
            assertEquals(0L, policy.withJitter(-1, random))
        }
    }
}
