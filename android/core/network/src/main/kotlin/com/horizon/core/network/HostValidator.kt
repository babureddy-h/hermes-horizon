package com.horizon.core.network

/** Outcome of validating a user-entered Mac address / host (S03 #11, S04 #12). */
sealed interface HostValidation {
    data class Valid(val host: String, val port: Int, val baseUrl: String) : HostValidation

    data class Invalid(val reason: String) : HostValidation
}

/**
 * Validates the Mac address entered during setup and settings edits.
 *
 * Pure logic with no Android or network dependencies so it is unit-testable on
 * the JVM. Reasons are plain language because they are shown to the user
 * (S04-T3); nothing here ever echoes a secret.
 */
object HostValidator {
    /** Frozen story hint: the setup screen advertises port 8642 (S03-T1, S04-T1). */
    const val PORT_HINT: Int = 8642

    private const val MAX_HOST_LENGTH = 253
    private const val MAX_LABEL_LENGTH = 63
    private const val MIN_PORT = 1
    private const val MAX_PORT = 65535
    private const val IPV4_OCTET_COUNT = 4
    private const val IPV4_MAX_OCTET = 255
    private const val IPV4_MAX_DIGITS = 3
    private const val HOSTNAME_MIN_LABELS = 2

    private val hostnameLabel = Regex("^[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?$")
    private val hostnameTld = Regex("^[A-Za-z]+$")

    @Suppress("ReturnCount")
    fun validate(
        rawInput: String,
        defaultPort: Int = PORT_HINT,
    ): HostValidation {
        val input = rawInput.trim()
        if (input.isEmpty()) {
            return HostValidation.Invalid("Enter your Mac address, like 192.168.1.10 or mac.local.")
        }
        var hostPart = input
        var port = defaultPort
        val colonIndex = hostPart.lastIndexOf(':')
        if (colonIndex >= 0) {
            val portText = hostPart.substring(colonIndex + 1)
            val parsedPort =
                portText.toIntOrNull()
                    ?: return HostValidation.Invalid("The port after the colon must be a number.")
            if (parsedPort < MIN_PORT || parsedPort > MAX_PORT) {
                return HostValidation.Invalid("The port must be between $MIN_PORT and $MAX_PORT.")
            }
            port = parsedPort
            hostPart = hostPart.substring(0, colonIndex)
        }
        if (hostPart.isEmpty()) {
            return HostValidation.Invalid("Enter the Mac address before the port, for example 192.168.1.10:$port.")
        }
        if (hostPart.length > MAX_HOST_LENGTH) {
            return HostValidation.Invalid("That address is too long to be valid.")
        }
        if (!isValidHost(hostPart)) {
            return HostValidation.Invalid(
                "That doesn't look like a Mac address. Try 192.168.1.10, mac.local or localhost.",
            )
        }
        return HostValidation.Valid(host = hostPart, port = port, baseUrl = baseUrl(hostPart, port))
    }

    fun baseUrl(
        host: String,
        port: Int,
    ): String = "https://$host:$port"

    @Suppress("ReturnCount")
    private fun isValidHost(host: String): Boolean {
        if (host.equals("localhost", ignoreCase = true)) {
            return true
        }
        if (host.all { character -> character.isDigit() || character == '.' }) {
            return isIpv4(host)
        }
        val labels = host.split('.')
        if (labels.size < HOSTNAME_MIN_LABELS) {
            return false
        }
        val tld = labels.last()
        if (!hostnameTld.matches(tld)) {
            return false
        }
        return labels.dropLast(1).all { label ->
            label.length in 1..MAX_LABEL_LENGTH && hostnameLabel.matches(label)
        }
    }

    private fun isIpv4(host: String): Boolean {
        val octets = host.split('.')
        if (octets.size != IPV4_OCTET_COUNT) {
            return false
        }
        return octets.all { octet ->
            octet.isNotEmpty() &&
                octet.length <= IPV4_MAX_DIGITS &&
                octet.all { character -> character.isDigit() } &&
                (octet.toIntOrNull() ?: INVALID_OCTET) in 0..IPV4_MAX_OCTET
        }
    }

    private const val INVALID_OCTET = -1
}
