package com.horizon.feature.lock

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import javax.inject.Inject
import javax.inject.Singleton

enum class AuthState {
    LOCKED,
    UNLOCKED,
}

interface AuthControllerOwner {
    val authController: AuthController
}

@Singleton
class AuthController
    @Inject
    constructor() {
        private val mutableState = MutableStateFlow(AuthState.LOCKED)
        val state: StateFlow<AuthState> = mutableState.asStateFlow()

        private val mutableRejections = MutableStateFlow(0)
        val rejections: StateFlow<Int> = mutableRejections.asStateFlow()

        private val mutableStatus = MutableStateFlow(STATUS_LOCKED_DEFAULT)
        val status: StateFlow<String> = mutableStatus.asStateFlow()

        fun lock() {
            mutableState.value = AuthState.LOCKED
            mutableStatus.value = STATUS_LOCKED_DEFAULT
        }

        fun unlock() {
            mutableState.value = AuthState.UNLOCKED
            mutableStatus.value = STATUS_UNLOCKED
        }

        fun updateLockedStatus(statusText: String) {
            if (mutableState.value == AuthState.LOCKED) {
                if (statusText == STATUS_RETRY_REQUIRED) mutableRejections.value += 1
                mutableStatus.value = statusText
            }
        }

        fun applySeamResult(result: String) {
            when (result.trim().lowercase()) {
                SEAM_SUCCESS -> unlock()
                SEAM_CANCEL, SEAM_DENY -> {
                    mutableState.value = AuthState.LOCKED
                    updateLockedStatus(STATUS_RETRY_REQUIRED)
                }
            }
        }

        companion object {
            const val STATUS_LOCKED_DEFAULT = "Unlock to continue"
            const val STATUS_RETRY_REQUIRED = "Authentication required — use retry"
            const val STATUS_UNAVAILABLE = "Device auth unavailable — use retry"
            const val STATUS_UNLOCKED = "Unlocked"

            private const val SEAM_SUCCESS = "success"
            private const val SEAM_CANCEL = "cancel"
            private const val SEAM_DENY = "deny"
        }
    }
