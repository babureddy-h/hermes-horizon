package com.horizon.core.session

/** Interactive item that can resurface after reconnect (S08 #16, R-006). */
data class PendingItem(val id: String, val kind: String)

/** Keeps insertion-ordered snapshots of unresolved interactive items (S08 #16, R-006). */
class PendingItemRegistry {
    private val active = linkedMapOf<String, PendingItem>()
    private val resolved = mutableSetOf<String>()

    @Synchronized
    fun add(item: PendingItem) {
        if (item.id !in resolved) active.putIfAbsent(item.id, item)
    }

    @Synchronized
    fun resolve(id: String) {
        if (active.remove(id) != null) resolved.add(id)
    }

    @Synchronized
    fun activeItems(): List<PendingItem> = active.values.toList()

    fun resurface(): List<PendingItem> = activeItems()
}
