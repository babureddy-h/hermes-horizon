package com.horizon.feature.onboarding

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.ViewModelProvider.AndroidViewModelFactory.Companion.APPLICATION_KEY
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.CreationExtras
import com.horizon.core.network.ProbeOutcome
import com.horizon.core.session.StoredCredential
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

data class SetupUiState(
    val host: String = "",
    val token: String = "",
    val hostError: String? = null,
    val tokenError: String? = null,
    val statusText: String? = null,
    val statusIsError: Boolean = false,
    val busy: Boolean = false,
    val canSave: Boolean = false,
) {
    // The token must never reach logs or diagnostics, so it is excluded from toString.
    override fun toString(): String = "SetupUiState(host=$host, busy=$busy, canSave=$canSave)"
}

internal fun SetupUiState.withValidation(): SetupUiState {
    val result = SetupValidation.validate(host, token)
    return if (result is SetupValidation.Result.Invalid) {
        copy(
            hostError = if (host.isBlank()) null else result.hostError,
            tokenError = if (token.isBlank()) null else result.tokenError,
            canSave = false,
        )
    } else {
        copy(hostError = null, tokenError = null, canSave = true)
    }
}

class SetupViewModel(
    private val owner: SetupOwner,
    private val ioDispatcher: CoroutineDispatcher = Dispatchers.IO,
) : ViewModel() {
    private val mutableState =
        MutableStateFlow(SetupUiState(host = owner.sessionController.knownHostOrNull().orEmpty()))
    val state: StateFlow<SetupUiState> = mutableState.asStateFlow()

    init {
        mutableState.update { it.withValidation() }
    }

    fun onHostChange(value: String) {
        mutableState.update { it.copy(host = value, statusText = null).withValidation() }
    }

    fun onTokenChange(value: String) {
        mutableState.update { it.copy(token = value, statusText = null).withValidation() }
    }

    /** Advisory probe: result is shown but never gates [save] and is never logged. */
    fun verifyConnection() {
        val current = mutableState.value
        if (current.busy) return
        mutableState.update { it.copy(busy = true, statusText = STATUS_CHECKING, statusIsError = false) }
        viewModelScope.launch {
            val outcome =
                withContext(ioDispatcher) {
                    runCatching { owner.verifyConnection(current.host.trim(), current.token.trim()) }
                        .getOrElse { ProbeOutcome.Unreachable(UNREACHABLE_DETAIL) }
                }
            mutableState.update {
                it.copy(busy = false, statusText = describe(outcome), statusIsError = outcome != ProbeOutcome.Connected)
            }
        }
    }

    fun save() {
        val current = mutableState.value
        if (current.busy) return
        val valid = SetupValidation.validate(current.host, current.token) as? SetupValidation.Result.Ok ?: return
        mutableState.update { it.copy(busy = true, statusText = null) }
        viewModelScope.launch {
            val saved =
                withContext(ioDispatcher) {
                    owner.saveCredential(StoredCredential(valid.host, valid.port, valid.token))
                }
            // On success the app router leaves this screen; only failure needs UI feedback.
            mutableState.update {
                it.copy(busy = false, statusText = if (saved) null else SAVE_FAILED, statusIsError = !saved)
            }
        }
    }

    companion object {
        const val STATUS_CHECKING = "Checking connection…"
        const val STATUS_CONNECTED = "Connected to your Mac."
        const val STATUS_REJECTED = "Your Mac rejected these credentials."
        const val STATUS_UNEXPECTED = "Your Mac answered, but not as expected."
        const val STATUS_UNREACHABLE = "Couldn't reach your Mac."
        const val STATUS_HALTED = "Session locked — re-enter your credentials."
        const val SAVE_FAILED = "Couldn't verify or save this device token. Check the gateway address and try again."
        private const val UNREACHABLE_DETAIL = "Probe failed"

        fun describe(outcome: ProbeOutcome): String =
            when (outcome) {
                ProbeOutcome.Connected -> STATUS_CONNECTED
                ProbeOutcome.Unauthorized -> STATUS_REJECTED
                is ProbeOutcome.UnexpectedStatus -> STATUS_UNEXPECTED
                is ProbeOutcome.Unreachable -> STATUS_UNREACHABLE
                ProbeOutcome.TrafficHalted -> STATUS_HALTED
            }

        val Factory: ViewModelProvider.Factory =
            object : ViewModelProvider.Factory {
                @Suppress("UNCHECKED_CAST")
                override fun <T : ViewModel> create(
                    modelClass: Class<T>,
                    extras: CreationExtras,
                ): T {
                    val app = checkNotNull(extras[APPLICATION_KEY])
                    return SetupViewModel(app as SetupOwner) as T
                }
            }
    }
}
