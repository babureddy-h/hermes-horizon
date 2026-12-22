package com.horizon.core.network

import kotlin.random.Random

/** Capped exponential retry delays with optional jitter (S08 #16, R-006). */
class BackoffPolicy {
    fun delayForAttempt(attempt: Int): Long {
        val exponent = attempt.coerceIn(1, CAP_ATTEMPT) - 1
        return (BASE_MILLIS shl exponent).coerceAtMost(CAP_MILLIS)
    }

    fun withJitter(
        delayMillis: Long,
        random: Random = Random.Default,
    ): Long {
        val bounded = delayMillis.coerceIn(0, CAP_MILLIS)
        val spread = (bounded * JITTER_FRACTION).toLong()
        return bounded + random.nextLong(-spread, spread + 1)
    }

    private companion object {
        const val BASE_MILLIS = 1_000L
        const val CAP_MILLIS = 30_000L
        const val CAP_ATTEMPT = 6
        const val JITTER_FRACTION = 0.2
    }
}
