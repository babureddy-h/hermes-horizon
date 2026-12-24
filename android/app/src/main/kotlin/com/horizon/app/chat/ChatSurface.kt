@file:Suppress("FunctionNaming", "ktlint:standard:function-naming")

package com.horizon.app.chat

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.horizon.ui.ThemeRegistry
import kotlinx.coroutines.delay
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.ceil

private val schemaKey =
    mapOf(
        "form" to "fields",
        "single_select" to "options",
        "multi_select" to "options",
        "clarification" to "options",
        "suggestions" to "suggestions",
    )

private const val MAX_SURFACE_BYTES = 64 * 1024
private const val COUNTDOWN_UPDATE_MILLIS = 250L
private const val SECONDS_PER_MINUTE = 60
private const val MILLIS_PER_SECOND = 1000.0

private fun supported(
    surface: JSONObject,
    props: JSONObject,
    kind: String,
): Boolean {
    if (surface.toString().toByteArray().size > MAX_SURFACE_BYTES) return false
    return when {
        kind == "plain_text" -> props.opt("text") is String
        surface.string("promptId").isEmpty() -> false
        kind == "approval" -> true
        else -> validRecords(props.optJSONArray(schemaKey[kind].orEmpty()), kind)
    }
}

private fun validRecords(
    items: JSONArray?,
    kind: String,
): Boolean {
    if (items == null) return false
    val records = items.objects()
    return records.size == items.length() &&
        records.all { it.string("id").isNotBlank() && it.opt("label") is String } &&
        records.map { it.string("id") }.distinct().size == records.size &&
        (kind != "form" || records.all { it.string("type") in setOf("", "text", "email") })
}

@Composable
internal fun ChatSurface(
    entry: JSONObject,
    deadline: Double,
    submitting: Boolean,
    restrictOwnerActions: Boolean,
    onAnswer: (JSONObject, JSONObject) -> Unit,
) {
    val data = entry.optJSONObject("surface") ?: return
    val sid = data.string("surfaceId")
    val kind = data.string("componentType")
    val props = data.optJSONObject("props")
    if (props == null || !supported(data, props, kind)) {
        Text(data.string("fallbackText"), Modifier.fillMaxWidth().chatTag("horizon_fallback_$sid"))
        return
    }
    if (restrictOwnerActions && kind == "approval" && data.optBoolean("ownerOnly")) {
        Text("Owner-only action", Modifier.fillMaxWidth().chatTag("horizon_restricted_$sid"))
        return
    }
    val status = if (submitting && entry.string("status") == "open") "submitting" else entry.string("status")
    val focus = LocalFocusManager.current
    val keyboard = LocalSoftwareKeyboardController.current
    val submit: (JSONObject) -> Unit = {
        focus.clearFocus()
        keyboard?.hide()
        onAnswer(data, it)
    }
    Column(
        Modifier.fillMaxWidth().chatTag("horizon_surface_$sid $status")
            .background(MaterialTheme.colorScheme.surface, MaterialTheme.shapes.small)
            .padding(ThemeRegistry.spacing.xs.dp),
        verticalArrangement = Arrangement.spacedBy(ThemeRegistry.spacing.xs.dp),
    ) {
        val title = props.string("title")
        if (title.isNotEmpty()) Text(title, style = MaterialTheme.typography.titleSmall)
        when {
            status == "submitting" -> Text("Sending…")
            status != "open" -> Text(settlementLabel(entry.optJSONObject("settlement"), status))
            kind == "plain_text" -> Text(props.string("text"))
            kind == "form" -> ChatForm(sid, props.optJSONArray("fields").objects(), submit)
            kind == "approval" -> Approval(sid, props.string("details"), deadline, submit)
            kind == "suggestions" -> Suggestions(sid, props.optJSONArray("suggestions").objects(), submit)
            else -> Choice(sid, kind, props.optJSONArray(schemaKey.getValue(kind)).objects(), submit)
        }
    }
}

private fun settlementLabel(
    settlement: JSONObject?,
    status: String,
): String {
    val decisionLabel =
        if (status == "settled") {
            when (settlement?.optJSONObject("answer")?.string("decision")) {
                "approve" -> "Approved"
                "deny" -> "Denied"
                else -> null
            }
        } else {
            null
        }
    return decisionLabel ?: settlement?.string("displayText").orEmpty().ifBlank { status }
}

private val emailPattern = Regex("[^@\\s]+@[^@\\s]+\\.[^@\\s]+")

private fun fieldError(
    field: JSONObject,
    value: String,
): String? =
    when {
        value.isBlank() && field.optBoolean("required") -> "Required"
        value.isNotBlank() && field.string("type") == "email" && !emailPattern.matches(value) ->
            "Enter a valid email address"
        else -> null
    }

@Composable
private fun ChatForm(
    sid: String,
    fields: List<JSONObject>,
    submit: (JSONObject) -> Unit,
) {
    val values = remember { mutableStateMapOf<String, String>() }
    for (field in fields) {
        val id = field.string("id")
        val value = values[id].orEmpty()
        ChatField(
            value,
            { values[id] = it },
            "horizon_form_${sid}_field_$id",
            field.string("label"),
            modifier = Modifier.fillMaxWidth(),
            keyboard = if (field.string("type") == "email") KeyboardType.Email else KeyboardType.Text,
        )
        val error = fieldError(field, value)
        if (id in values && error != null) {
            Text(error, Modifier.chatTag("horizon_form_${sid}_error_$id"), color = MaterialTheme.colorScheme.error)
        }
    }
    val valid = fields.all { fieldError(it, values[it.string("id")].orEmpty()) == null }
    ChatAction("Send", "horizon_form_${sid}_send", enabled = valid) {
        submit(json("kind" to "form", "fields" to JSONObject(values.toMap())))
    }
}

@Composable
private fun Choice(
    sid: String,
    kind: String,
    options: List<JSONObject>,
    submit: (JSONObject) -> Unit,
) {
    val multi = kind == "multi_select"
    val prefix = if (kind == "clarification") "horizon_clarify_$sid" else "horizon_choice_$sid"
    val optionTag = "${prefix}_option_"
    var picks by remember { mutableStateOf(emptySet<String>()) }
    var otherSelected by remember { mutableStateOf(false) }
    var other by remember { mutableStateOf("") }
    for (option in options) {
        val id = option.string("id")
        ChatAction(option.string("label"), optionTag + id, selected = id in picks, modifier = Modifier.fillMaxWidth()) {
            if (multi) {
                picks = if (id in picks) picks - id else picks + id
            } else {
                picks = setOf(id)
                otherSelected = false
            }
        }
    }
    ChatAction("Other", optionTag + "other", selected = otherSelected, modifier = Modifier.fillMaxWidth()) {
        otherSelected = !otherSelected
        if (!multi) picks = emptySet()
    }
    if (otherSelected) {
        ChatField(other, { other = it }, "${prefix}_other_field", "Type your answer")
    }
    ChatAction("Send", "${prefix}_send", enabled = !otherSelected || other.isNotBlank()) {
        if (otherSelected || picks.isNotEmpty()) {
            val text = other.takeIf { otherSelected }
            submit(json("kind" to "choice", "optionIds" to JSONArray(picks.toList()), "otherText" to text))
        }
    }
}

@Composable
private fun Suggestions(
    sid: String,
    options: List<JSONObject>,
    submit: (JSONObject) -> Unit,
) {
    val prefix = "horizon_suggestions_$sid"
    val optionTag = "horizon_suggestion_${sid}_"
    var otherSelected by remember { mutableStateOf(false) }
    var other by remember { mutableStateOf("") }
    Column(Modifier.chatTag(prefix), verticalArrangement = Arrangement.spacedBy(ThemeRegistry.spacing.xs.dp)) {
        for (option in options) {
            val id = option.string("id")
            ChatAction(option.string("label"), optionTag + id, modifier = Modifier.fillMaxWidth()) {
                submit(json("kind" to "suggestion", "suggestionId" to id))
            }
        }
        ChatAction("Other", optionTag + "other", selected = otherSelected, modifier = Modifier.fillMaxWidth()) {
            otherSelected = !otherSelected
        }
        if (otherSelected) {
            ChatField(other, { other = it }, "${prefix}_other_field", "Type your answer")
            ChatAction("Send", "${prefix}_send", enabled = other.isNotBlank()) {
                submit(json("kind" to "suggestion", "otherText" to other))
            }
        }
    }
}

@Composable
private fun Approval(
    sid: String,
    details: String,
    deadline: Double,
    submit: (JSONObject) -> Unit,
) {
    var seconds by remember(deadline) { mutableStateOf(remaining(deadline)) }
    LaunchedEffect(deadline) {
        while (seconds > 0) {
            delay(COUNTDOWN_UPDATE_MILLIS)
            seconds = remaining(deadline)
        }
    }
    if (details.isNotEmpty()) Text(details)
    if (deadline > 0) {
        val minutes = seconds / SECONDS_PER_MINUTE
        val remainder = (seconds % SECONDS_PER_MINUTE).toString().padStart(2, '0')
        Text("Auto-deny in $minutes:$remainder")
    }
    Row(horizontalArrangement = Arrangement.spacedBy(ThemeRegistry.spacing.sm.dp)) {
        ChatAction("Approve", "horizon_approval_${sid}_approve", enabled = deadline <= 0 || seconds > 0) {
            submit(json("kind" to "decision", "decision" to "approve"))
        }
        ChatAction("Deny", "horizon_approval_${sid}_deny", enabled = deadline <= 0 || seconds > 0) {
            submit(json("kind" to "decision", "decision" to "deny"))
        }
    }
}

private fun remaining(deadline: Double): Long {
    val now = System.currentTimeMillis() / MILLIS_PER_SECOND
    return ceil(deadline - now).toLong().coerceAtLeast(0)
}
