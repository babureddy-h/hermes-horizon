package com.horizon.feature.lock

import androidx.biometric.BiometricManager.Authenticators.BIOMETRIC_STRONG
import androidx.biometric.BiometricManager.Authenticators.BIOMETRIC_WEAK
import androidx.biometric.BiometricManager.Authenticators.DEVICE_CREDENTIAL
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

// Defect D-001, Step 3.2:2 / Batch B002. Invariant under test: a negative-button
// label is NEVER paired with an allowed-authenticator set that includes
// DEVICE_CREDENTIAL (androidx.biometric 1.1.0 throws IllegalArgumentException).
class BiometricAuthPromptConfigTest {
    @Test
    fun deviceCredentialAloneYieldsNoLabel() {
        assertNull(negativeButtonLabelFor(DEVICE_CREDENTIAL, LABEL))
    }

    @Test
    fun strongOrCredentialYieldsNoLabel() {
        assertNull(negativeButtonLabelFor(BIOMETRIC_STRONG or DEVICE_CREDENTIAL, LABEL))
    }

    @Test
    fun weakOrCredentialYieldsNoLabel() {
        assertNull(negativeButtonLabelFor(BIOMETRIC_WEAK or DEVICE_CREDENTIAL, LABEL))
    }

    @Test
    fun strongAloneReturnsCandidateUnchanged() {
        assertEquals(LABEL, negativeButtonLabelFor(BIOMETRIC_STRONG, LABEL))
    }

    @Test
    fun nullCandidateWithoutCredentialYieldsNull() {
        assertNull(negativeButtonLabelFor(BIOMETRIC_STRONG, null))
    }

    private companion object {
        const val LABEL = "Use device credential"
    }
}
