package com.horizon.ui

import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.ColorScheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.horizon.design.Dimens
import com.horizon.design.DuskTokenSet
import com.horizon.design.IconSize
import com.horizon.design.Spacing
import com.horizon.design.TypeScale

data class DuskExtendedColors(
    val bg: Color,
    val surfaceS0: Color,
    val surfaceS1: Color,
    val surfaceS2: Color,
    val surfaceS3: Color,
    val surfaceS4: Color,
    val hairline: Color,
    val hairlineStrong: Color,
    val ink: Color,
    val inkMuted: Color,
    val inkFaint: Color,
    val primary: Color,
    val primaryDim: Color,
    val onPrimary: Color,
    val primaryContainer: Color,
    val primaryContainerStrong: Color,
    val success: Color,
    val successContainer: Color,
    val warning: Color,
    val warningContainer: Color,
    val warningInk: Color,
    val danger: Color,
    val dangerContainer: Color,
)

object ThemeRegistry {
    private const val HEX_RADIX = 16
    private const val RGB_HEX_LEN = 6
    private const val ARGB_HEX_LEN = 8
    private const val CHANNEL_MAX = 255f
    private const val RGBA_EXPECTED_PARTS = 4
    private const val IDX_FIRST = 0
    private const val IDX_SECOND = 1
    private const val IDX_THIRD = 2
    private const val IDX_FOURTH = 3
    private const val PAIR_STEP = 2

    val palette: DuskExtendedColors by lazy {
        DuskExtendedColors(
            bg = parseTokenColor("bg"),
            surfaceS0 = parseTokenColor("surface_s0"),
            surfaceS1 = parseTokenColor("surface_s1"),
            surfaceS2 = parseTokenColor("surface_s2"),
            surfaceS3 = parseTokenColor("surface_s3"),
            surfaceS4 = parseTokenColor("surface_s4"),
            hairline = parseTokenColor("hairline"),
            hairlineStrong = parseTokenColor("hairline_strong"),
            ink = parseTokenColor("ink"),
            inkMuted = parseTokenColor("ink_muted"),
            inkFaint = parseTokenColor("ink_faint"),
            primary = parseTokenColor("primary"),
            primaryDim = parseTokenColor("primary_dim"),
            onPrimary = parseTokenColor("on_primary"),
            primaryContainer = parseTokenColor("primary_container"),
            primaryContainerStrong = parseTokenColor("primary_container_strong"),
            success = parseTokenColor("success"),
            successContainer = parseTokenColor("success_container"),
            warning = parseTokenColor("warning"),
            warningContainer = parseTokenColor("warning_container"),
            warningInk = parseTokenColor("warning_ink"),
            danger = parseTokenColor("danger"),
            dangerContainer = parseTokenColor("danger_container"),
        )
    }

    val colorScheme: ColorScheme by lazy {
        val p = palette
        darkColorScheme(
            primary = p.primary,
            onPrimary = p.onPrimary,
            primaryContainer = p.primaryContainer,
            onPrimaryContainer = p.ink,
            secondary = p.primaryDim,
            onSecondary = p.onPrimary,
            secondaryContainer = p.surfaceS2,
            onSecondaryContainer = p.ink,
            tertiary = p.success,
            onTertiary = p.bg,
            tertiaryContainer = p.successContainer,
            onTertiaryContainer = p.ink,
            background = p.bg,
            onBackground = p.ink,
            surface = p.surfaceS0,
            onSurface = p.ink,
            surfaceVariant = p.surfaceS1,
            onSurfaceVariant = p.inkMuted,
            outline = p.hairlineStrong,
            outlineVariant = p.hairline,
            error = p.danger,
            onError = p.bg,
            errorContainer = p.dangerContainer,
            onErrorContainer = p.danger,
        )
    }

    val typography: Typography by lazy {
        val bodyFamily = resolveFontFamily(DuskTokenSet.requireToken("font_body"))
        val monoFamily = resolveFontFamily(DuskTokenSet.requireToken("font_mono"))
        Typography(
            headlineLarge =
                TextStyle(
                    fontFamily = bodyFamily,
                    fontWeight = FontWeight.SemiBold,
                    fontSize = TypeScale.headline_large_sp.sp,
                    lineHeight = TypeScale.headline_large_line_sp.sp,
                ),
            titleMedium =
                TextStyle(
                    fontFamily = bodyFamily,
                    fontWeight = FontWeight.Medium,
                    fontSize = TypeScale.title_medium_sp.sp,
                    lineHeight = TypeScale.title_medium_line_sp.sp,
                ),
            bodyLarge =
                TextStyle(
                    fontFamily = bodyFamily,
                    fontWeight = FontWeight.Normal,
                    fontSize = TypeScale.body_large_sp.sp,
                    lineHeight = TypeScale.body_large_line_sp.sp,
                ),
            bodyMedium =
                TextStyle(
                    fontFamily = bodyFamily,
                    fontWeight = FontWeight.Normal,
                    fontSize = TypeScale.body_medium_sp.sp,
                    lineHeight = TypeScale.body_medium_line_sp.sp,
                ),
            labelLarge =
                TextStyle(
                    fontFamily = monoFamily,
                    fontWeight = FontWeight.Medium,
                    fontSize = TypeScale.label_large_sp.sp,
                    lineHeight = TypeScale.label_large_line_sp.sp,
                ),
        )
    }

    val fieldShape: Shape by lazy { parseRadiusShape("radius_field") }
    val cardShape: Shape by lazy { parseRadiusShape("radius_card") }
    val sheetShape: Shape by lazy { parseRadiusShape("radius_sheet") }
    val buttonShape: Shape by lazy { parseRadiusShape("radius_button") }

    val shapes: Shapes by lazy {
        Shapes(
            extraSmall = parseRadiusShape("radius_field"),
            small = parseRadiusShape("radius_field"),
            medium = parseRadiusShape("radius_card"),
            large = parseRadiusShape("radius_sheet"),
            extraLarge = parseRadiusShape("radius_phone"),
        )
    }

    val spacing: Spacing = Spacing
    val iconSizes: IconSize = IconSize
    val dimens: Dimens = Dimens

    val lockScreenPadding: Dp = Dimens.lock_screen_padding.dp
    val cardPadding: Dp = Dimens.card_padding.dp
    val hairlineStroke: Dp = Dimens.hairline_stroke.dp
    val buttonMinHeight: Dp = Dimens.button_min_height.dp
    val fieldHeight: Dp = Dimens.field_height.dp
    val maxCardWidth: Dp = Dimens.max_card_width.dp

    private fun resolveFontFamily(roleName: String): FontFamily =
        if (roleName.contains("Mono", ignoreCase = true)) {
            FontFamily.Monospace
        } else {
            FontFamily.Default
        }

    private fun parseRadiusShape(tokenKey: String): RoundedCornerShape {
        val raw = DuskTokenSet.requireToken(tokenKey).trim()
        if (raw.equals("pill", ignoreCase = true)) {
            return RoundedCornerShape(percent = Dimens.pill_percent)
        }
        val numeric = raw.removeSuffix("dp").trim().toInt()
        return RoundedCornerShape(size = numeric.dp)
    }

    private fun parseTokenColor(tokenKey: String): Color = parseColorString(DuskTokenSet.requireToken(tokenKey))

    private fun parseColorString(rawValue: String): Color {
        val text = rawValue.trim()
        return if (text.startsWith("rgba(", ignoreCase = true) && text.endsWith(")")) {
            val inner = text.substringAfter("(").substringBeforeLast(")")
            val parts = inner.split(",").map { it.trim() }
            require(parts.size == RGBA_EXPECTED_PARTS) { "Invalid rgba token: $rawValue" }
            val r = parts[IDX_FIRST].toInt() / CHANNEL_MAX
            val g = parts[IDX_SECOND].toInt() / CHANNEL_MAX
            val b = parts[IDX_THIRD].toInt() / CHANNEL_MAX
            val a = parts[IDX_FOURTH].toFloat()
            Color(red = r, green = g, blue = b, alpha = a)
        } else {
            val clean = text.removePrefix("#")
            when (clean.length) {
                RGB_HEX_LEN -> {
                    val r = clean.substring(IDX_FIRST, PAIR_STEP).toInt(HEX_RADIX) / CHANNEL_MAX
                    val g =
                        clean.substring(PAIR_STEP, PAIR_STEP * PAIR_STEP)
                            .toInt(HEX_RADIX) / CHANNEL_MAX
                    val b =
                        clean.substring(PAIR_STEP * PAIR_STEP, RGB_HEX_LEN)
                            .toInt(HEX_RADIX) / CHANNEL_MAX
                    Color(red = r, green = g, blue = b, alpha = 1f)
                }
                ARGB_HEX_LEN -> {
                    val a = clean.substring(IDX_FIRST, PAIR_STEP).toInt(HEX_RADIX) / CHANNEL_MAX
                    val r =
                        clean.substring(PAIR_STEP, PAIR_STEP * PAIR_STEP)
                            .toInt(HEX_RADIX) / CHANNEL_MAX
                    val g =
                        clean.substring(PAIR_STEP * PAIR_STEP, RGB_HEX_LEN)
                            .toInt(HEX_RADIX) / CHANNEL_MAX
                    val b = clean.substring(RGB_HEX_LEN, ARGB_HEX_LEN).toInt(HEX_RADIX) / CHANNEL_MAX
                    Color(red = r, green = g, blue = b, alpha = a)
                }
                else -> error("Unsupported hex token format: $rawValue")
            }
        }
    }
}
