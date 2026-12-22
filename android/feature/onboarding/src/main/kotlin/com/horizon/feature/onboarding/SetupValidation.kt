package com.horizon.feature.onboarding

import com.horizon.core.network.HostValidation
import com.horizon.core.network.HostValidator

/** Pure, JVM-testable validation of the setup form. Never echoes the token. */
object SetupValidation {
    /** Shortest accepted bearer token, after trimming. */
    const val MIN_TOKEN_LENGTH: Int = 8

    const val TOKEN_BLANK_ERROR = "Enter the access key from your Mac."
    const val TOKEN_SHORT_ERROR = "That access key is too short."

    sealed interface Result {
        /** Both fields are acceptable; [host]/[port] come from [HostValidator], [token] is trimmed. */
        data class Ok(
            val host: String,
            val port: Int,
            val token: String,
        ) : Result {
            override fun toString(): String = "Ok(host=$host, port=$port)"
        }

        data class Invalid(
            val hostError: String?,
            val tokenError: String?,
        ) : Result
    }

    fun validate(
        host: String,
        token: String,
    ): Result {
        val hostResult = HostValidator.validate(host)
        val trimmed = token.trim()
        val tokenError =
            when {
                trimmed.isEmpty() -> TOKEN_BLANK_ERROR
                trimmed.length < MIN_TOKEN_LENGTH -> TOKEN_SHORT_ERROR
                else -> null
            }
        val hostError = (hostResult as? HostValidation.Invalid)?.reason
        return if (hostResult is HostValidation.Valid && tokenError == null) {
            Result.Ok(hostResult.host, hostResult.port, trimmed)
        } else {
            Result.Invalid(hostError, tokenError)
        }
    }
}
