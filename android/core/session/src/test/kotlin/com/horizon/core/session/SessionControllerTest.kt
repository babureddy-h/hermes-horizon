package com.horizon.core.session

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

private class FakeVault(
    var stored: StoredCredential? = null,
    var failSave: Boolean = false,
    var failLoad: Boolean = false,
) : CredentialVault {
    var clearCount = 0

    override fun load(): StoredCredential? {
        if (failLoad) error("corrupt")
        return stored
    }

    override fun save(credential: StoredCredential): Boolean {
        if (failSave) return false
        stored = credential
        return true
    }

    override fun clear() {
        clearCount++
        stored = null
    }
}

class SessionControllerTest {
    private val credential = StoredCredential(host = "mac.local", port = 8642, bearer = "sentinel-bearer-value")

    @Test
    fun startsUnknown() {
        assertEquals(SessionState.UNKNOWN, SessionController(FakeVault()).state.value)
    }

    @Test
    fun restoreWithoutCredentialIsUnpaired() {
        val controller = SessionController(FakeVault())
        controller.restore()
        assertEquals(SessionState.UNPAIRED, controller.state.value)
        assertNull(controller.bearerOrNull())
    }

    @Test
    fun restoreWithCredentialIsPaired() {
        val controller = SessionController(FakeVault(stored = credential))
        controller.restore()
        assertEquals(SessionState.PAIRED, controller.state.value)
        assertEquals(credential.bearer, controller.bearerOrNull())
        assertEquals("mac.local", controller.knownHostOrNull())
        assertEquals(8642, controller.knownPort())
    }

    @Test
    fun restoreWithCorruptVaultIsUnpairedAndClearsBlob() {
        val vault = FakeVault(stored = credential, failLoad = true)
        val controller = SessionController(vault)
        controller.restore()
        assertEquals(SessionState.UNPAIRED, controller.state.value)
        assertEquals(1, vault.clearCount)
    }

    @Test
    fun markPairedPersistsThenTransitions() {
        val vault = FakeVault()
        val controller = SessionController(vault)
        controller.restore()
        assertTrue(controller.markPaired(credential))
        assertEquals(credential, vault.stored)
        assertEquals(SessionState.PAIRED, controller.state.value)
        assertEquals(credential.bearer, controller.bearerOrNull())
    }

    @Test
    fun markPairedVaultFailureStaysUnpaired() {
        val vault = FakeVault(failSave = true)
        val controller = SessionController(vault)
        controller.restore()
        assertFalse(controller.markPaired(credential))
        assertEquals(SessionState.UNPAIRED, controller.state.value)
        assertNull(controller.bearerOrNull())
        assertNull(vault.stored)
    }

    @Test
    fun onUnauthorizedRetainsHostAndDropsBearer() {
        val controller = SessionController(FakeVault(stored = credential))
        controller.restore()
        controller.onUnauthorized()
        assertEquals(SessionState.LOCKED_OUT, controller.state.value)
        assertNull(controller.bearerOrNull())
        assertEquals("mac.local", controller.knownHostOrNull())
        assertEquals(8642, controller.knownPort())
    }

    @Test
    fun forgetReturnsToUnpairedAndClears() {
        val vault = FakeVault(stored = credential)
        val controller = SessionController(vault)
        controller.restore()
        controller.forget()
        assertEquals(SessionState.UNPAIRED, controller.state.value)
        assertNull(vault.stored)
        assertNull(controller.bearerOrNull())
        assertNull(controller.knownHostOrNull())
    }

    @Test
    fun toStringMasksBearer() {
        val text = credential.toString()
        assertFalse(text.contains(credential.bearer))
        assertTrue(text.contains("****"))
        assertTrue(text.contains("mac.local"))
    }
}
