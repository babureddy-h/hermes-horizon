package com.horizon.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable

@Suppress("FunctionNaming", "ktlint:standard:function-naming")
@Composable
fun HorizonTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = ThemeRegistry.colorScheme,
        typography = ThemeRegistry.typography,
        shapes = ThemeRegistry.shapes,
        content = content,
    )
}
