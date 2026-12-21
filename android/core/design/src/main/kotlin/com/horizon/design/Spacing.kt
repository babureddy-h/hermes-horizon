@file:Suppress("ktlint:standard:property-naming")

package com.horizon.design

/**
 * Pure integer spacing, icon-size, and component dimension tokens (dp/sp units applied in UI layer).
 */
object Spacing {
    const val xs: Int = 4
    const val sm: Int = 8
    const val md: Int = 12
    const val lg: Int = 16
    const val xl: Int = 24
    const val xxl: Int = 32
}

object IconSize {
    const val sm: Int = 16
    const val md: Int = 24
    const val lg: Int = 32
    const val hero: Int = 48
}

object Dimens {
    const val lock_screen_padding: Int = Spacing.xl
    const val card_padding: Int = Spacing.lg
    const val button_horizontal_padding: Int = Spacing.xl
    const val button_vertical_padding: Int = Spacing.md
    const val button_min_height: Int = 48
    const val field_height: Int = 56
    const val hairline_stroke: Int = 1
    const val pill_percent: Int = 50
    const val max_card_width: Int = 420
}

object TypeScale {
    const val headline_large_sp: Int = 30
    const val headline_large_line_sp: Int = 38
    const val title_medium_sp: Int = 18
    const val title_medium_line_sp: Int = 26
    const val body_large_sp: Int = 16
    const val body_large_line_sp: Int = 24
    const val body_medium_sp: Int = 14
    const val body_medium_line_sp: Int = 20
    const val label_large_sp: Int = 15
    const val label_large_line_sp: Int = 20
}
