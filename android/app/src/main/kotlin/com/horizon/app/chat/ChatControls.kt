@file:Suppress("FunctionNaming", "ktlint:standard:function-naming")

package com.horizon.app.chat

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.wrapContentHeight
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.disabled
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import com.horizon.ui.ThemeRegistry

internal fun Modifier.chatTag(tag: String): Modifier = semantics { contentDescription = tag }

@Suppress("LongParameterList")
@Composable
internal fun ChatField(
    value: String,
    change: (String) -> Unit,
    tag: String,
    label: String,
    modifier: Modifier = Modifier,
    keyboard: KeyboardType = KeyboardType.Text,
) {
    val colors = MaterialTheme.colorScheme
    Box(modifier, contentAlignment = Alignment.CenterStart) {
        BasicTextField(
            value = value,
            onValueChange = change,
            modifier = Modifier.chatTag(tag),
            singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = keyboard, autoCorrectEnabled = false),
            visualTransformation =
                if (keyboard == KeyboardType.Password) {
                    PasswordVisualTransformation()
                } else {
                    VisualTransformation.None
                },
            textStyle = MaterialTheme.typography.bodyMedium.copy(color = colors.onSurface),
            cursorBrush = SolidColor(colors.primary),
            decorationBox = { field ->
                Box(
                    Modifier.fillMaxWidth().heightIn(min = ThemeRegistry.spacing.xxl.dp)
                        .border(ThemeRegistry.hairlineStroke, colors.outline, MaterialTheme.shapes.small)
                        .padding(horizontal = ThemeRegistry.spacing.sm.dp, vertical = ThemeRegistry.spacing.xs.dp),
                    contentAlignment = Alignment.CenterStart,
                ) {
                    field()
                }
            },
        )
        if (value.isEmpty()) {
            Text(
                label,
                Modifier.padding(horizontal = ThemeRegistry.spacing.sm.dp).clearAndSetSemantics {},
                color = colors.onSurfaceVariant,
                style = MaterialTheme.typography.bodyMedium,
            )
        }
    }
}

@Suppress("LongParameterList")
@Composable
internal fun ChatAction(
    label: String,
    tag: String,
    enabled: Boolean = true,
    selected: Boolean? = null,
    modifier: Modifier = Modifier,
    onClick: () -> Unit,
) {
    val shape = MaterialTheme.shapes.small
    val colors = MaterialTheme.colorScheme
    val action =
        if (selected == null) {
            Modifier.clickable(enabled = enabled, role = Role.Button, onClick = onClick)
        } else {
            Modifier.selectable(selected, enabled = enabled, role = Role.Tab, onClick = onClick)
        }
    Text(
        text = label,
        modifier =
            modifier.then(action)
                .then(if (enabled) Modifier else Modifier.semantics { disabled() })
                .chatTag(tag)
                .background(if (selected == true) colors.primaryContainer else colors.surfaceVariant, shape)
                .heightIn(min = ThemeRegistry.spacing.xxl.dp)
                .wrapContentHeight(Alignment.CenterVertically)
                .padding(horizontal = ThemeRegistry.spacing.sm.dp, vertical = ThemeRegistry.spacing.xs.dp),
        color = if (enabled) colors.onSurface else colors.onSurfaceVariant,
    )
}
