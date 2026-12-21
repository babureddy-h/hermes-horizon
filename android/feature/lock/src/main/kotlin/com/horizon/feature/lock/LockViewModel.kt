package com.horizon.feature.lock

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.ViewModelProvider.AndroidViewModelFactory.Companion.APPLICATION_KEY
import androidx.lifecycle.viewmodel.CreationExtras
import kotlinx.coroutines.flow.StateFlow
import javax.inject.Inject

class LockViewModel
    @Inject
    constructor(
        val authController: AuthController,
    ) : ViewModel() {
        val authState: StateFlow<AuthState> = authController.state
        val statusText: StateFlow<String> = authController.status

        private var initialPromptConsumed: Boolean = false

        fun consumeInitialPrompt(): Boolean {
            if (initialPromptConsumed) {
                return false
            }
            initialPromptConsumed = true
            return true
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
                        val owner = app as AuthControllerOwner
                        return LockViewModel(owner.authController) as T
                    }
                }
        }
    }
