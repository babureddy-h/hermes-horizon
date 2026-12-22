package com.horizon.core.session

import kotlinx.coroutines.CoroutineScope
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.coroutines.EmptyCoroutineContext

class MeshAccessControllerTest {
    private val vault = FakeVault()
    private val scope = CoroutineScope(EmptyCoroutineContext)

    @Test
    fun ownerStartsDisabledAndRestoresStoredConsent() {
        assertFalse(controller(DeviceRole.OWNER).state.value.enabled)
        vault.enabled = true
        assertTrue(controller(DeviceRole.OWNER).state.value.enabled)
        vault.failRead = true
        assertFalse(controller(DeviceRole.OWNER).state.value.enabled)
    }

    @Test
    fun ownerCanEnableAndDisable() {
        val controller = controller(DeviceRole.OWNER)

        assertEquals(MeshAccessResult.OK(MeshAccessState(true, DeviceRole.OWNER)), controller.enable())
        assertTrue(controller.state.value.enabled)
        assertEquals(listOf(true), vault.writes)

        assertEquals(MeshAccessResult.OK(MeshAccessState(false, DeviceRole.OWNER)), controller.disable())
        assertFalse(controller.state.value.enabled)
        assertEquals(listOf(true, false), vault.writes)
    }

    @Test
    fun secondaryCanNeitherEnableNorDisable() {
        vault.enabled = true
        val controller = controller(DeviceRole.SECONDARY)
        val before = MeshAccessState(false, DeviceRole.SECONDARY)

        assertEquals(before, controller.state.value)
        assertEquals(MeshAccessResult.DeniedNotOwner, controller.enable())
        assertEquals(MeshAccessResult.DeniedNotOwner, controller.disable())
        assertEquals(before, controller.state.value)
        assertTrue(vault.writes.isEmpty())
        assertTrue(vault.enabled)
    }

    private fun controller(role: DeviceRole) = MeshAccessController(vault, DeviceRoleProvider { role }, scope)

    private class FakeVault : MeshConsentVault {
        var enabled = false
        var failRead = false
        val writes = mutableListOf<Boolean>()

        override fun loadEnabled(): Boolean {
            check(!failRead)
            return enabled
        }

        override fun saveEnabled(enabled: Boolean) {
            writes.add(enabled)
            this.enabled = enabled
        }

        override fun clear() {
            enabled = false
        }
    }
}
