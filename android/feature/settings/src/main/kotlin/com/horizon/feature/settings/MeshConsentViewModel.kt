package com.horizon.feature.settings

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.ViewModelProvider.AndroidViewModelFactory.Companion.APPLICATION_KEY
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.CreationExtras
import com.horizon.core.session.DeviceRole
import com.horizon.core.session.MeshAccessController
import com.horizon.core.session.MeshAccessResult
import com.horizon.core.session.MeshAccessState
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** Settings presentation state (Step 3.2:2 / Batch B002, R-008). */
data class MeshConsentUiState(
    val access: MeshAccessState = MeshAccessState(enabled = false, role = DeviceRole.SECONDARY),
    val confirming: Boolean = false,
    val saving: Boolean = false,
    val saveFailed: Boolean = false,
)

/** Requires confirmation before enabling mesh access (Step 3.2:2 / Batch B002, R-008). */
class MeshConsentViewModel(owner: SettingsOwner) : ViewModel() {
    private lateinit var controller: MeshAccessController
    private val confirmation = MeshConsentConfirmation()
    private val mutableState = MutableStateFlow(MeshConsentUiState())

    /** Consent control state (Step 3.2:2 / Batch B002, R-008). */
    val state: StateFlow<MeshConsentUiState> = mutableState.asStateFlow()

    init {
        viewModelScope.launch {
            controller = withContext(Dispatchers.IO) { owner.meshAccessController }
            controller.state.collect { access -> mutableState.update { it.copy(access = access) } }
        }
    }

    /** Opens confirmation or immediately disables access (Step 3.2:2 / Batch B002, R-008). */
    fun onToggle(enabled: Boolean) {
        val current = state.value
        if (current.saving || current.access.role != DeviceRole.OWNER) return
        if (enabled) {
            confirmation.request(current.access)
            mutableState.update { it.copy(confirming = confirmation.pending, saveFailed = false) }
        } else {
            dismiss()
            save(false)
        }
    }

    /** Records consent only for an open confirmation (Step 3.2:2 / Batch B002, R-008). */
    fun enableConfirmed() {
        if (confirmation.consume()) save(true)
    }

    /** Cancels a pending opt-in (Step 3.2:2 / Batch B002, R-008). */
    fun dismiss() {
        confirmation.dismiss()
        mutableState.update { it.copy(confirming = false) }
    }

    private fun save(enabled: Boolean) {
        mutableState.update { it.copy(confirming = false, saving = true, saveFailed = false) }
        viewModelScope.launch {
            val result = withContext(Dispatchers.IO) { if (enabled) controller.enable() else controller.disable() }
            mutableState.update {
                it.copy(access = controller.state.value, saving = false, saveFailed = result !is MeshAccessResult.OK)
            }
        }
    }

    companion object {
        /** Resolves the application-owned controller (Step 3.2:2 / Batch B002, R-008). */
        val Factory: ViewModelProvider.Factory =
            object : ViewModelProvider.Factory {
                @Suppress("UNCHECKED_CAST")
                override fun <T : ViewModel> create(
                    modelClass: Class<T>,
                    extras: CreationExtras,
                ): T {
                    val app = checkNotNull(extras[APPLICATION_KEY])
                    return MeshConsentViewModel(app as SettingsOwner) as T
                }
            }
    }
}
