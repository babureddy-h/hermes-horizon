package com.horizon.core.session

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/** Device's role in mesh consent (Step 3.2:2 / Batch B002, R-008). */
enum class DeviceRole {
    OWNER,
    SECONDARY,
}

/** Trusted source of the device's role (Step 3.2:2 / Batch B002, R-008). */
fun interface DeviceRoleProvider {
    /** Returns this device's role (Step 3.2:2 / Batch B002, R-008). */
    fun role(): DeviceRole
}

/** Synchronous storage boundary for mesh consent (Step 3.2:2 / Batch B002, R-008). */
interface MeshConsentVault {
    /** Returns whether consent is recorded (Step 3.2:2 / Batch B002, R-008). */
    fun loadEnabled(): Boolean

    /** Persists the consent choice or throws on write failure (Step 3.2:2 / Batch B002, R-008). */
    fun saveEnabled(enabled: Boolean)

    /** Removes consent (Step 3.2:2 / Batch B002, R-008). */
    fun clear()
}

/** Role and effective consent state (Step 3.2:2 / Batch B002, R-008). */
data class MeshAccessState(val enabled: Boolean, val role: DeviceRole)

/** Outcome of a consent change (Step 3.2:2 / Batch B002, R-008). */
sealed interface MeshAccessResult {
    /** Successfully persisted the new state (Step 3.2:2 / Batch B002, R-008). */
    data class OK(val state: MeshAccessState) : MeshAccessResult

    /** Secondary devices cannot change consent (Step 3.2:2 / Batch B002, R-008). */
    data object DeniedNotOwner : MeshAccessResult

    /** The consent write failed (Step 3.2:2 / Batch B002, R-008). */
    data object PersistenceFailed : MeshAccessResult
}

/** Records owner consent locally. Construct and call from IO (Step 3.2:2 / Batch B002, R-008). */
class MeshAccessController(
    private val vault: MeshConsentVault,
    private val roleProvider: DeviceRoleProvider,
    @Suppress("UNUSED_PARAMETER") scope: CoroutineScope,
) {
    private val mutableState =
        MutableStateFlow(
            roleProvider.role().let { role ->
                MeshAccessState(
                    enabled = role == DeviceRole.OWNER && runCatching { vault.loadEnabled() }.getOrDefault(false),
                    role = role,
                )
            },
        )

    /** Current consent and role (Step 3.2:2 / Batch B002, R-008). */
    val state: StateFlow<MeshAccessState> = mutableState.asStateFlow()

    /** Records confirmed owner opt-in (Step 3.2:2 / Batch B002, R-008). */
    @Synchronized
    fun enable(): MeshAccessResult = changeConsent(true)

    /** Owner kill switch. Secondary devices are denied in both directions (Step 3.2:2 / Batch B002, R-008; S10-T4). */
    @Synchronized
    fun disable(): MeshAccessResult = changeConsent(false)

    private fun changeConsent(enabled: Boolean): MeshAccessResult {
        val role = roleProvider.role()
        if (role != DeviceRole.OWNER) return MeshAccessResult.DeniedNotOwner
        return if (runCatching { vault.saveEnabled(enabled) }.isSuccess) {
            val updated = MeshAccessState(enabled, role)
            mutableState.value = updated
            MeshAccessResult.OK(updated)
        } else {
            MeshAccessResult.PersistenceFailed
        }
    }
}
