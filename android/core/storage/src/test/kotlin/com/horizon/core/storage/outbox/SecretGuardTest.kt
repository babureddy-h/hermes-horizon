package com.horizon.core.storage.outbox

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Test

/** Covers the queue's API boundary for secret prompts (S09-T5/R-015). */
class SecretGuardTest {
    @Test
    fun onlyNonSecretInputKindsAndTextEnqueueAreExposed() {
        assertEquals(setOf("TEXT_MESSAGE", "FORM_ANSWER"), OutboxKind.values().map { it.name }.toSet())
        val enqueueMethods = OfflineQueueCoordinator::class.java.methods.filter { it.name.startsWith("enqueue") }
        assertEquals(listOf("enqueueText"), enqueueMethods.map { it.name })
        assertEquals(listOf(String::class.java, String::class.java), enqueueMethods.single().parameterTypes.toList())
    }

    @Test
    fun recordDiagnosticsOmitTheBody() {
        assertFalse(input("first").toString().contains("ordinary input"))
    }
}
