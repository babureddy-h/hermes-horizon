package com.horizon.core.session

/**
 * Gateway pairing credential: the Mac host address, port and the bearer credential.
 *
 * The bearer value is never rendered by [toString]; logs, diagnostics and UI states
 * must only ever show the mask (Step 3.2:2 / Batch B002, R-001).
 */
data class StoredCredential(
    val host: String,
    val port: Int,
    val bearer: String,
) {
    override fun toString(): String = "StoredCredential(host=$host, port=$port, bearer=" + MASK + ")"

    private companion object {
        const val MASK = "****"
    }
}
