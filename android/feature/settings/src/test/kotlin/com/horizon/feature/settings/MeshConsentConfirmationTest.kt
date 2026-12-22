package com.horizon.feature.settings

import com.horizon.core.session.DeviceRole
import com.horizon.core.session.MeshAccessState
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MeshConsentConfirmationTest {
    private val consent = MeshConsentConfirmation()
    private val ownerOff = MeshAccessState(enabled = false, role = DeviceRole.OWNER)

    @Test
    fun allowRequiresAnOpenConfirmationAndConsumesItOnce() {
        assertFalse(consent.consume())
        consent.request(ownerOff)
        assertTrue(consent.pending)
        assertTrue(consent.consume())
        assertFalse(consent.consume())
    }

    @Test
    fun cancelPreventsEnable() {
        consent.request(ownerOff)
        consent.dismiss()

        assertFalse(consent.pending)
        assertFalse(consent.consume())
    }

    @Test
    fun secondaryCannotOpenConfirmation() {
        consent.request(ownerOff.copy(role = DeviceRole.SECONDARY))

        assertFalse(consent.pending)
        assertFalse(consent.consume())
    }
}
