package com.horizon.feature.lock

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class DeviceCredentialConvergenceEventsTest {
    private val events = mutableListOf<String>()
    private val log: (String) -> Unit = { events += it }
    private var nowMillis = STARTUP_MILLIS
    private var keyguardLocked = false
    private val tracker =
        DeviceCredentialConvergence(
            isKeyguardLocked = { keyguardLocked },
            nowMillis = { nowMillis },
            eventLog = log,
        )

    @Test
    fun swipeOnlyKeyguardDoesNotOpenWindow() {
        tracker.armIfCredentialKeyguardAtStartup(true, false, STARTUP_MILLIS)

        assertEquals(
            listOf(
                "event=arm_request keyguard_locked=true keyguard_secure=false startup_millis=1000 prior_armed=false",
                "event=arm_decision armed=false reason=keyguard_insecure",
            ),
            events,
        )
    }

    @Test
    fun unlockedKeyguardDoesNotArm() {
        tracker.armIfCredentialKeyguardAtStartup(false, true, STARTUP_MILLIS)

        assertEquals("event=arm_decision armed=false reason=keyguard_not_locked", events.last())
    }

    @Test
    fun credentialKeyguardOpensWindow() {
        arm()

        assertEquals(
            listOf(
                "event=arm_request keyguard_locked=true keyguard_secure=true startup_millis=1000 prior_armed=false",
                "event=arm_decision armed=true reason=credential_keyguard",
                "event=window_open startup_millis=1000 window_millis=30000",
            ),
            events,
        )
    }

    @Test
    fun consumeLogsAgeAndDischargeInOrderAndGrantsOnlyOnce() {
        arm()
        nowMillis = 6_000L

        assertTrue(tracker.consume(appStillLocked = true))
        assertFalse(tracker.consume(appStillLocked = true))
        assertEquals(
            listOf(
                "event=credential_consumed age_millis=5000 window_millis=30000",
                "event=window_closed reason=consumed age_millis=5000",
                "event=discharge reason=credential_consumed",
                "event=converge_suppressed reason=not_armed armed=false prompt_interacted=false",
            ),
            events.drop(3),
        )
    }

    @Test
    fun unarmedTrackerSuppressesConvergence() {
        assertFalse(tracker.shouldConverge(appStillLocked = true))
        assertEquals(
            listOf("event=converge_suppressed reason=not_armed armed=false prompt_interacted=false"),
            events,
        )
    }

    @Test
    fun unlockedAppSuppressesConvergence() {
        arm()

        assertFalse(tracker.consume(appStillLocked = false))
        assertEquals(
            "event=converge_suppressed reason=app_not_locked armed=true prompt_interacted=false",
            events.last(),
        )
    }

    @Test
    fun lockedKeyguardSuppressesConvergence() {
        arm()
        keyguardLocked = true

        assertFalse(tracker.shouldConverge(appStillLocked = true))
        assertEquals(
            "event=converge_suppressed reason=keyguard_still_locked armed=true prompt_interacted=false",
            events.last(),
        )
    }

    @Test
    fun expiredWindowLogsClosureOnceAndSuppressionOnEveryCheck() {
        arm()
        expireWindow()

        val suppressed = "event=converge_suppressed reason=window_closed armed=true prompt_interacted=false"
        assertEquals(listOf(EXPIRED_EVENT, suppressed, suppressed), events.drop(3))
    }

    @Test
    fun startingPromptSessionLeavesConvergenceEligible() {
        arm()
        tracker.notePromptSessionStarted()

        assertEquals("event=prompt_session_started note=platform_callback_takes_over", events.last())
        assertTrue(tracker.shouldConverge(appStillLocked = true))
    }

    @Test
    fun answeringPromptWhileArmedDischargesEligibility() {
        arm()
        tracker.notePromptAnswered()

        assertFalse(tracker.shouldConverge(appStillLocked = true))
        assertEquals(
            listOf(
                "event=discharge reason=prompt_answered",
                "event=converge_suppressed reason=prompt_interacted armed=true prompt_interacted=true",
            ),
            events.drop(3),
        )
    }

    @Test
    fun answeringPromptWhileUnarmedDoesNotLogDischarge() {
        tracker.notePromptAnswered()

        assertTrue(events.isEmpty())
    }

    @Test
    fun manualDisarmLogsClosureAndDischargeOnlyWhileArmed() {
        arm()
        nowMillis = 2_000L

        tracker.disarm()
        tracker.disarm()
        assertEquals(
            listOf(
                "event=window_closed reason=manual_disarm age_millis=1000",
                "event=discharge reason=manual_disarm",
            ),
            events.drop(3),
        )
    }

    @Test
    fun rearmDischargesPreviousArmingAndResetsExpiryLogging() {
        arm()
        expireWindow()
        events.clear()

        tracker.armIfCredentialKeyguardAtStartup(true, true, nowMillis)
        expireWindow()
        assertEquals(
            listOf(
                "event=discharge reason=replaced_by_rearm",
                "event=arm_request keyguard_locked=true keyguard_secure=true startup_millis=31001 prior_armed=true",
                "event=arm_decision armed=true reason=credential_keyguard",
                "event=window_open startup_millis=31001 window_millis=30000",
            ),
            events.take(4),
        )
        assertEquals(1, events.count { it == EXPIRED_EVENT })
    }

    private fun arm() {
        tracker.armIfCredentialKeyguardAtStartup(true, true, STARTUP_MILLIS)
    }

    private fun expireWindow() {
        nowMillis += DeviceCredentialConvergence.CONVERGENCE_WINDOW_MILLIS + 1
        repeat(2) { assertFalse(tracker.shouldConverge(appStillLocked = true)) }
    }

    private companion object {
        const val STARTUP_MILLIS = 1_000L
        const val EXPIRED_EVENT = "event=window_closed reason=expired age_millis=30001"
    }
}
