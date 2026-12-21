package com.horizon.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextFieldColors
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
fun PrimaryButton(
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Button(
        onClick = onClick,
        modifier = modifier.defaultMinSize(minHeight = ThemeRegistry.buttonMinHeight),
        shape = ThemeRegistry.buttonShape,
        colors =
            ButtonDefaults.buttonColors(
                containerColor = ThemeRegistry.palette.primary,
                contentColor = ThemeRegistry.palette.onPrimary,
            ),
        contentPadding =
            PaddingValues(
                horizontal = ThemeRegistry.dimens.button_horizontal_padding.dp,
                vertical = ThemeRegistry.dimens.button_vertical_padding.dp,
            ),
    ) {
        Text(
            text = label,
            style = ThemeRegistry.typography.labelLarge,
        )
    }
}

@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
fun CardSurface(
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit,
) {
    Surface(
        modifier = modifier,
        shape = ThemeRegistry.cardShape,
        color = ThemeRegistry.palette.surfaceS1,
        contentColor = ThemeRegistry.palette.ink,
        border = BorderStroke(ThemeRegistry.hairlineStroke, ThemeRegistry.palette.hairline),
    ) {
        Box(modifier = Modifier.padding(ThemeRegistry.cardPadding)) {
            content()
        }
    }
}

object TextFieldStyle {
    @Composable
    fun colors(): TextFieldColors =
        OutlinedTextFieldDefaults.colors(
            focusedTextColor = ThemeRegistry.palette.ink,
            unfocusedTextColor = ThemeRegistry.palette.ink,
            focusedContainerColor = ThemeRegistry.palette.surfaceS0,
            unfocusedContainerColor = ThemeRegistry.palette.surfaceS0,
            focusedBorderColor = ThemeRegistry.palette.primary,
            unfocusedBorderColor = ThemeRegistry.palette.hairlineStrong,
            cursorColor = ThemeRegistry.palette.primary,
        )
}
