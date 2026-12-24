package com.horizon.feature.onboarding

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.ViewModelProvider.AndroidViewModelFactory.Companion.APPLICATION_KEY
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.CreationExtras
import com.horizon.core.network.ProbeOutcome
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** State holder for [ReEntryScreen]; reuses [SetupUiState] (token excluded from toString). */
class ReEntryViewModel(
    private val owner: SetupOwner,
    private val coordinator: ReEntryCoordinator =
        ReEntryCoordinator(owner.sessionController, saveCredential = owner::saveCredential),
    private val ioDispatcher: CoroutineDispatcher = Dispatchers.IO,
) : ViewModel() {
    private val mutableState = MutableStateFlow(SetupUiState(host = coordinator.prefilledHost()).withValidation())
    val state: StateFlow<SetupUiState> = mutableState.asStateFlow()

    internal fun prepareForReEntry() {
        mutableState.value = SetupUiState(host = coordinator.prefilledHost())
    }

    fun onHostChange(value: String) {
        mutableState.update { it.copy(host = value, statusText = null).withValidation() }
    }

    fun onTokenChange(value: String) {
        mutableState.update { it.copy(token = value, statusText = null).withValidation() }
    }

    /** Advisory probe of the candidate credentials; never gates [save]. */
    fun verifyConnection() {
        val current = mutableState.value
        if (current.busy) return
        mutableState.update { it.copy(busy = true, statusText = SetupViewModel.STATUS_CHECKING, statusIsError = false) }
        viewModelScope.launch {
            val outcome =
                withContext(ioDispatcher) {
                    runCatching { owner.verifyConnection(current.host.trim(), current.token.trim()) }
                        .getOrElse { ProbeOutcome.Unreachable("Probe failed") }
                }
            mutableState.update {
                it.copy(
                    busy = false,
                    statusText = SetupViewModel.describe(outcome),
                    statusIsError = outcome != ProbeOutcome.Connected,
                )
            }
        }
    }

    fun save() {
        val current = mutableState.value
        if (current.busy) return
        mutableState.update { it.copy(busy = true, statusText = null) }
        viewModelScope.launch {
            val result = coordinator.save(current.host, current.token)
            // On success the session router leaves this screen; only failure needs feedback.
            mutableState.update {
                when (result) {
                    ReEntryCoordinator.SaveResult.Saved -> SetupUiState(host = coordinator.prefilledHost())
                    is ReEntryCoordinator.SaveResult.Invalid -> it.copy(busy = false).withValidation()
                    ReEntryCoordinator.SaveResult.StoreFailed ->
                        it.copy(busy = false, statusText = SetupViewModel.SAVE_FAILED, statusIsError = true)
                }
            }
        }
    }

    fun clearCredentials() {
        if (mutableState.value.busy) return
        mutableState.update { it.copy(busy = true, statusText = null) }
        viewModelScope.launch {
            coordinator.clear()
            prepareForReEntry()
        }
    }

    companion object {
        val Factory: ViewModelProvider.Factory =
            object : ViewModelProvider.Factory {
                @Suppress("UNCHECKED_CAST")
                override fun <T : ViewModel> create(
                    modelClass: Class<T>,
                    extras: CreationExtras,
                ): T {
                    val app = checkNotNull(extras[APPLICATION_KEY])
                    return ReEntryViewModel(app as SetupOwner) as T
                }
            }
    }
}
