package com.horizon.design

/**
 * Canonical Dusk semantic design token roles and values (DC-1).
 */
object DuskTokenRoles {
    const val BG: String = "bg"
    const val PRIMARY: String = "primary"
    const val INK: String = "ink"
}

object DuskTokenSet {
    private val tokens: Map<String, String> =
        linkedMapOf(
            "bg" to "#0a0d13",
            "surface_s0" to "#0e121a",
            "surface_s1" to "#141a25",
            "surface_s2" to "#1a2130",
            "surface_s3" to "#212a3b",
            "surface_s4" to "#2b3548",
            "hairline" to "rgba(255,255,255,0.07)",
            "hairline_strong" to "rgba(255,255,255,0.13)",
            "ink" to "#eaeef6",
            "ink_muted" to "#a9b1c3",
            "ink_faint" to "#737c90",
            "primary" to "#ffae83",
            "primary_dim" to "#ffc7a8",
            "on_primary" to "#401905",
            "primary_container" to "rgba(255,174,131,0.16)",
            "primary_container_strong" to "rgba(255,174,131,0.28)",
            "success" to "#7be0b0",
            "success_container" to "rgba(123,224,176,0.14)",
            "warning" to "#f2c14e",
            "warning_container" to "rgba(242,193,78,0.13)",
            "warning_ink" to "#f6d998",
            "danger" to "#ff8fa3",
            "danger_container" to "rgba(255,143,163,0.14)",
            "radius_phone" to "46dp",
            "radius_sheet" to "28dp",
            "radius_card" to "20dp",
            "radius_field" to "14dp",
            "radius_button" to "pill",
            "elevation_low" to "elev1",
            "elevation_mid" to "elev2",
            "elevation_phone" to "elevPhone",
            "font_body" to "RobotoFlex",
            "font_mono" to "RobotoMono",
        )

    fun tokenMap(): Map<String, String> = tokens

    fun requireToken(key: String): String = requireNotNull(tokens[key]) { "Unknown Dusk token role: $key" }
}
