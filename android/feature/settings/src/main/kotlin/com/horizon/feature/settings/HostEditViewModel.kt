package com.horizon.feature.settings

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.ViewModelProvider.AndroidViewModelFactory.Companion.APPLICATION_KEY
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.CreationExtras
import com.horizon.core.network.ConnectionTestResult
import com.horizon.core.network.HostValidation
import com.horizon.core.network.HostValidator
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** Address editing and connection test state (S07 #15, R-005). */
data class HostEditUiState(
    val host: String = "",
    val hostError: String? = null,
    val canSave: Boolean = false,
    val busy: Boolean = false,
    val statusText: String? = null,
    val statusIsError: Boolean = false,
    val savedJustNow: Boolean = false,
    val canTest: Boolean = false,
    val testing: Boolean = false,
    val testResult: ConnectionTestResult? = null,
) {
    // Compact on purpose. The user-entered address is excluded.
    override fun toString(): String = "HostEditUiState(busy=$busy, canSave=$canSave, testing=$testing)"
}

/** Saves the edited address and tests the stored gateway (S07 #15, R-005). */
class HostEditViewModel(
    private val owner: SettingsOwner,
    private val ioDispatcher: CoroutineDispatcher = Dispatchers.IO,
) : ViewModel() {
    private val coordinator = HostSaveCoordinator(owner.sessionController, owner.vault)
    private val storedHost = owner.sessionController.knownHostOrNull()
    private val mutableState =
        MutableStateFlow(HostEditUiState(host = storedHost.orEmpty(), canTest = storedHost != null))
    val state: StateFlow<HostEditUiState> = mutableState.asStateFlow()

    init {
        mutableState.update { it.withValidation() }
    }

    fun onHostChange(value: String) {
        mutableState.update {
            it.copy(host = value, statusText = null, savedJustNow = false, testResult = null).withValidation()
        }
    }

    fun save() {
        val current = mutableState.value
        if (current.busy || current.testing || !current.canSave) return
        val valid = HostValidator.validate(current.host) as? HostValidation.Valid ?: return
        mutableState.update { it.copy(busy = true, statusText = null, savedJustNow = false, testResult = null) }
        viewModelScope.launch {
            val result = withContext(ioDispatcher) { coordinator.saveHost(valid.host, valid.port) }
            val known = owner.sessionController.knownHostOrNull().orEmpty()
            mutableState.update { apply(it, result, known) }
        }
    }

    fun testConnection() {
        val current = mutableState.value
        if (current.busy || current.testing || owner.sessionController.knownHostOrNull() == null) return
        mutableState.update {
            it.copy(testing = true, statusText = null, statusIsError = false, testResult = null)
        }
        viewModelScope.launch {
            val result = withContext(ioDispatcher) { owner.runConnectionTest() }
            mutableState.update { it.copy(testing = false, testResult = result) }
        }
    }

    private fun apply(
        current: HostEditUiState,
        result: HostSaveCoordinator.Result,
        knownHost: String,
    ): HostEditUiState =
        when (result) {
            HostSaveCoordinator.Result.Saved ->
                current.copy(
                    host = knownHost,
                    busy = false,
                    statusText = STATUS_SAVED,
                    statusIsError = false,
                    savedJustNow = true,
                ).withValidation()
            HostSaveCoordinator.Result.SaveFailed, HostSaveCoordinator.Result.NoStoredCredential ->
                failed(current, knownHost, STATUS_SAVE_FAILED)
            HostSaveCoordinator.Result.RolledBack -> failed(current, knownHost, STATUS_ROLLED_BACK)
            HostSaveCoordinator.Result.RestoreFailed -> failed(current, knownHost, STATUS_RESTORE_FAILED)
        }

    private fun failed(
        current: HostEditUiState,
        knownHost: String,
        message: String,
    ): HostEditUiState =
        current.copy(
            host = knownHost,
            busy = false,
            statusText = message,
            statusIsError = true,
            savedJustNow = false,
        ).withValidation()

    private fun HostEditUiState.withValidation(): HostEditUiState =
        when (val result = HostValidator.validate(host)) {
            is HostValidation.Invalid ->
                copy(hostError = if (host.isBlank()) null else result.reason, canSave = false)
            is HostValidation.Valid -> copy(hostError = null, canSave = true)
        }

    companion object {
        const val PORT_HINT: Int = HostValidator.PORT_HINT
        const val STATUS_SAVED = "Address updated."
        const val STATUS_SAVE_FAILED = "Couldn't save the new address. Your current address is unchanged."
        const val STATUS_ROLLED_BACK = "Save failed verification — restored your previous address."
        const val STATUS_RESTORE_FAILED = "Something went wrong while saving. Please check your address in settings."

        val Factory: ViewModelProvider.Factory =
            object : ViewModelProvider.Factory {
                @Suppress("UNCHECKED_CAST")
                override fun <T : ViewModel> create(
                    modelClass: Class<T>,
                    extras: CreationExtras,
                ): T {
                    val app = checkNotNull(extras[APPLICATION_KEY])
                    return HostEditViewModel(app as SettingsOwner) as T
                }
            }
    }
}
