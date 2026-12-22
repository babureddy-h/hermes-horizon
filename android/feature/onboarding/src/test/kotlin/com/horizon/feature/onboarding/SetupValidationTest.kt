package com.horizon.feature.onboarding

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SetupValidationTest {
    private val goodToken = "x".repeat(SetupValidation.MIN_TOKEN_LENGTH)

    private fun ok(host: String) = SetupValidation.validate(host, goodToken)

    @Test
    fun acceptsIpv4WithDefaultPort() {
        val result = ok("192.168.1.10") as SetupValidation.Result.Ok
        assertEquals("192.168.1.10", result.host)
        assertEquals(8642, result.port)
    }

    @Test
    fun acceptsHostnameAndExplicitPort() {
        val result = ok(" mac.local:9000 ") as SetupValidation.Result.Ok
        assertEquals("mac.local", result.host)
        assertEquals(9000, result.port)
    }

    @Test
    fun acceptsLocalhost() {
        assertTrue(ok("localhost") is SetupValidation.Result.Ok)
    }

    @Test
    fun rejectsSchemePrefixedAndBadHosts() {
        listOf("https://mac.local", "300.1.1.1", "mac", "mac.local:99999", "mac.local:abc", ":8642").forEach {
            val result = ok(it)
            assertTrue("expected invalid: $it", result is SetupValidation.Result.Invalid)
            assertNotNull((result as SetupValidation.Result.Invalid).hostError)
        }
    }

    @Test
    fun blankHostIsInvalid() {
        val result = SetupValidation.validate("  ", goodToken) as SetupValidation.Result.Invalid
        assertNotNull(result.hostError)
        assertNull(result.tokenError)
    }

    @Test
    fun blankAndShortTokensAreInvalid() {
        val blank = SetupValidation.validate("mac.local", "   ") as SetupValidation.Result.Invalid
        assertEquals(SetupValidation.TOKEN_BLANK_ERROR, blank.tokenError)
        val short = SetupValidation.validate("mac.local", "abc") as SetupValidation.Result.Invalid
        assertEquals(SetupValidation.TOKEN_SHORT_ERROR, short.tokenError)
        assertNull(short.hostError)
    }

    @Test
    fun tokenIsTrimmedAndNeverPrinted() {
        val result = SetupValidation.validate("mac.local", "  $goodToken  ") as SetupValidation.Result.Ok
        assertEquals(goodToken, result.token)
        assertFalse(result.toString().contains(goodToken))
    }
}
