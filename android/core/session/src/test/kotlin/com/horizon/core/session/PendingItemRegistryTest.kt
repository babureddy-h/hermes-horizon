package com.horizon.core.session

import kotlin.test.Test
import kotlin.test.assertEquals

class PendingItemRegistryTest {
    private val registry = PendingItemRegistry()
    private val approval = PendingItem("approval", "approval")
    private val question = PendingItem("question", "question")
    private val settled = PendingItem("settled", "approval")

    @Test
    fun recoveryResurfacesOnlyActiveItemsInInsertionOrder() {
        listOf(approval, settled, question).forEach(registry::add)
        registry.resolve(settled.id)
        registry.resolve(settled.id)
        registry.add(settled)
        val active = listOf(approval, question)
        assertEquals(active, registry.resurface())
        assertEquals(active, registry.resurface())
    }

    @Test
    fun duplicatesAndUnknownResolutionsAreNoOpsAndSnapshotsAreIndependent() {
        registry.add(approval)
        registry.add(approval.copy(kind = "question"))
        registry.resolve(question.id)
        val snapshot = registry.activeItems()
        registry.add(question)
        assertEquals(listOf(approval), snapshot)
        assertEquals(listOf(approval, question), registry.activeItems())
    }
}
