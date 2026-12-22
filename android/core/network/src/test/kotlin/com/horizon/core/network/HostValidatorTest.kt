package com.horizon.core.network

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertIs
import kotlin.test.assertTrue

private const val ALT_PORT = 9000
private const val ZERO_PORT = 0
private const val HUGE_PORT = 70000
private const val HINT_PORT = 8642

class HostValidatorTest {
    @Test
    fun ipv4AddressUsesThePortHintByDefault() {
        val result = HostValidator.validate("192.168.1.10")
        assertIs<HostValidation.Valid>(result)
        assertEquals("192.168.1.10", result.host)
        assertEquals(HINT_PORT, result.port)
        assertEquals("https://192.168.1.10:$HINT_PORT", result.baseUrl)
    }

    @Test
    fun ipv4AddressAcceptsAnExplicitPort() {
        val result = HostValidator.validate("192.168.1.10:$ALT_PORT")
        assertIs<HostValidation.Valid>(result)
        assertEquals(ALT_PORT, result.port)
    }

    @Test
    fun localhostAndDotSeparatedHostnamesAreAccepted() {
        assertIs<HostValidation.Valid>(HostValidator.validate("localhost"))
        assertIs<HostValidation.Valid>(HostValidator.validate("mac.local"))
        assertIs<HostValidation.Valid>(HostValidator.validate("my-mac.farm.lan"))
    }

    @Test
    fun emptyInputIsRejectedWithAPlainReason() {
        val result = HostValidator.validate("   ")
        assertIs<HostValidation.Invalid>(result)
        assertTrue(result.reason.isNotBlank())
    }

    @Test
    fun nonNumericPortIsRejected() {
        assertIs<HostValidation.Invalid>(HostValidator.validate("mac.local:abc"))
    }

    @Test
    fun portsOutsideTheValidRangeAreRejected() {
        assertIs<HostValidation.Invalid>(HostValidator.validate("mac.local:$ZERO_PORT"))
        assertIs<HostValidation.Invalid>(HostValidator.validate("mac.local:$HUGE_PORT"))
    }

    @Test
    fun malformedIpv4AddressesAreRejected() {
        assertIs<HostValidation.Invalid>(HostValidator.validate("192.168.1"))
        assertIs<HostValidation.Invalid>(HostValidator.validate("192.168.1.999"))
        assertIs<HostValidation.Invalid>(HostValidator.validate("192.168.1.-10"))
    }

    @Test
    fun schemesSpacesAndBrokenLabelsAreRejected() {
        assertIs<HostValidation.Invalid>(HostValidator.validate("https://mac.local"))
        assertIs<HostValidation.Invalid>(HostValidator.validate("my mac.local"))
        assertIs<HostValidation.Invalid>(HostValidator.validate("-mac.local"))
        assertIs<HostValidation.Invalid>(HostValidator.validate("mac..local"))
    }

    @Test
    fun baseUrlHelperFormatsHttpsUrls() {
        assertEquals("https://mac.local:$HINT_PORT", HostValidator.baseUrl("mac.local", HINT_PORT))
    }

    @Test
    fun s04R002UnicodeHostsAreRejected() {
        assertIs<HostValidation.Invalid>(HostValidator.validate("मैक.local"))
        assertIs<HostValidation.Invalid>(HostValidator.validate("mac.локал"))
        assertIs<HostValidation.Invalid>(HostValidator.validate("mac.中国"))
        assertIs<HostValidation.Invalid>(HostValidator.validate("mac．local")) // fullwidth dot
        assertIs<HostValidation.Invalid>(HostValidator.validate("mac🦉.local"))
    }

    @Test
    fun s04R002SurroundingWhitespaceIsTrimmedButInternalWhitespaceIsRejected() {
        assertIs<HostValidation.Valid>(HostValidator.validate("  mac.local  "))
        assertIs<HostValidation.Invalid>(HostValidator.validate("mac\t.local"))
        assertIs<HostValidation.Invalid>(HostValidator.validate("192.168 .1.10"))
        assertIs<HostValidation.Invalid>(HostValidator.validate("mac.local: 9000"))
        assertIs<HostValidation.Invalid>(HostValidator.validate("mac.local:\t8642"))
    }

    @Test
    fun s04R002TrailingDotAndSingleLabelHostsAreRejected() {
        assertIs<HostValidation.Invalid>(HostValidator.validate("mac.local."))
        assertIs<HostValidation.Invalid>(HostValidator.validate("mac"))
    }

    @Test
    fun s04R002LabelAndTotalLengthBoundaries() {
        val longestLabel = "a".repeat(63)
        assertIs<HostValidation.Valid>(HostValidator.validate("$longestLabel.local"))
        assertIs<HostValidation.Invalid>(HostValidator.validate("${"a".repeat(64)}.local"))

        // Exactly 253 characters is legal; one character more is not.
        val exactly253 =
            "a".repeat(63) + "." + "b".repeat(63) + "." + "c".repeat(63) + "." + "d".repeat(55) + ".local"
        assertEquals(253, exactly253.length)
        assertIs<HostValidation.Valid>(HostValidator.validate(exactly253))
        assertIs<HostValidation.Invalid>(HostValidator.validate(exactly253.replace("d".repeat(55), "d".repeat(56))))
    }

    @Test
    fun s04R002UppercaseHostnameIsValid() {
        val result = HostValidator.validate("Gateway.LAN")
        assertIs<HostValidation.Valid>(result)
        assertEquals("Gateway.LAN", result.host)
    }
}
