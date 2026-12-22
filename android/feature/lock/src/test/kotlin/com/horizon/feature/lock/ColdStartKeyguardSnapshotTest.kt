package com.horizon.feature.lock

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ColdStartKeyguardSnapshotTest {
    @Test
    fun snapshotStartsUnrecordedAndLastRecordWins() {
        assertFalse(ColdStartKeyguardSnapshot.hasRecord)

        ColdStartKeyguardSnapshot.record(locked = true, secure = false)
        assertTrue(ColdStartKeyguardSnapshot.hasRecord)
        assertEquals(true, ColdStartKeyguardSnapshot.lockedAtProcessStart)
        assertEquals(false, ColdStartKeyguardSnapshot.secureAtProcessStart)

        ColdStartKeyguardSnapshot.record(locked = false, secure = true)
        assertTrue(ColdStartKeyguardSnapshot.hasRecord)
        assertEquals(false, ColdStartKeyguardSnapshot.lockedAtProcessStart)
        assertEquals(true, ColdStartKeyguardSnapshot.secureAtProcessStart)
    }
}
