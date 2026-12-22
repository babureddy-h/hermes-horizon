package com.horizon.feature.lock

import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Test

class ColdStartKeyguardSnapshotEventsTest {
    @After
    fun resetSnapshot() {
        ColdStartKeyguardSnapshot.resetForTests()
    }

    @Test
    fun sampleEventsReportPreviousValuesUntilSinkIsRemoved() {
        ColdStartKeyguardSnapshot.resetForTests()
        val events = mutableListOf<String>()

        ColdStartKeyguardSnapshot.setEventSink { events += it }
        ColdStartKeyguardSnapshot.record(locked = true, secure = true, sampledAtMillis = 123)
        ColdStartKeyguardSnapshot.record(locked = false, secure = true)
        ColdStartKeyguardSnapshot.setEventSink(null)
        ColdStartKeyguardSnapshot.record(locked = false, secure = false)

        assertEquals(
            listOf(
                "event=sink_installed tag=ColdStartKeyguardSnapshot",
                "event=snapshot_sample source=application_oncreate locked=true secure=true" +
                    " prev_locked=none prev_secure=none overwrite=false sampled_at_millis=123",
                "event=snapshot_sample source=application_oncreate locked=false secure=true" +
                    " prev_locked=true prev_secure=true overwrite=true sampled_at_millis=none",
            ),
            events,
        )
    }
}
