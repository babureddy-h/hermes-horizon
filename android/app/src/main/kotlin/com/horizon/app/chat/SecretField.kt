@file:Suppress("FunctionNaming", "ktlint:standard:function-naming")

package com.horizon.app.chat

import android.content.Context
import android.os.Build
import android.text.InputType
import android.text.method.PasswordTransformationMethod
import android.util.TypedValue
import android.view.View
import android.view.accessibility.AccessibilityNodeInfo
import android.view.inputmethod.EditorInfo
import android.widget.EditText
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.widget.doAfterTextChanged
import com.horizon.ui.ThemeRegistry

@Composable
internal fun SecretField(
    tag: String,
    change: (String) -> Unit,
) {
    val onChange = rememberUpdatedState(change)
    val colors = MaterialTheme.colorScheme
    val fontSize = MaterialTheme.typography.bodyMedium.fontSize
    AndroidView(
        factory = { context ->
            SecretEditText(context).apply {
                contentDescription = tag
                doAfterTextChanged { onChange.value(it?.toString().orEmpty()) }
            }
        },
        modifier =
            Modifier.fillMaxWidth().heightIn(min = ThemeRegistry.spacing.xxl.dp)
                .border(ThemeRegistry.hairlineStroke, colors.outline, MaterialTheme.shapes.small)
                .padding(horizontal = ThemeRegistry.spacing.sm.dp),
        onReset = null,
        onRelease = { it.text.clear() },
        update = {
            it.setTextColor(colors.onSurface.toArgb())
            it.setHintTextColor(colors.onSurfaceVariant.toArgb())
            it.setTextSize(TypedValue.COMPLEX_UNIT_SP, fontSize.value)
        },
    )
}

private class SecretEditText(context: Context) : EditText(context) {
    init {
        hint = "Secret"
        background = null
        setPadding(0, 0, 0, 0)
        setSingleLine(true)
        inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        transformationMethod = FullyMaskedTransformation
        imeOptions = EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING or EditorInfo.IME_FLAG_NO_EXTRACT_UI
        isSaveEnabled = false
        importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            importantForContentCapture = View.IMPORTANT_FOR_CONTENT_CAPTURE_NO
        }
    }

    override fun onInitializeAccessibilityNodeInfo(info: AccessibilityNodeInfo) {
        super.onInitializeAccessibilityNodeInfo(info)
        if (length() > 0) info.text = PASSWORD_MASK.toString().repeat(length())
    }
}

private const val PASSWORD_MASK = '•'

private object FullyMaskedTransformation : PasswordTransformationMethod() {
    override fun getTransformation(
        source: CharSequence,
        view: View,
    ): CharSequence =
        object : CharSequence {
            override val length: Int get() = source.length

            override fun get(index: Int): Char {
                checkIndex(index, index + 1)
                return PASSWORD_MASK
            }

            override fun subSequence(
                startIndex: Int,
                endIndex: Int,
            ): CharSequence {
                checkIndex(startIndex, endIndex)
                return PASSWORD_MASK.toString().repeat(endIndex - startIndex)
            }

            override fun toString(): String = PASSWORD_MASK.toString().repeat(length)

            private fun checkIndex(
                start: Int,
                end: Int,
            ) {
                if (start < 0 || start > end || end > length) {
                    throw IndexOutOfBoundsException("Invalid masked text range: $start..$end (length $length)")
                }
            }
        }
}
