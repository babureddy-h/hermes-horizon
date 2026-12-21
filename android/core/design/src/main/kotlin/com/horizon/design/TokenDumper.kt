package com.horizon.design

import java.io.File

fun main(args: Array<String>) {
    require(args.isNotEmpty()) { "Expected output file path argument for TokenDumper." }
    val outputFile = File(args[0])
    outputFile.parentFile?.mkdirs()

    val entries =
        DuskTokenSet.tokenMap().entries.joinToString(separator = ",\n") { (key, value) ->
            "  \"${escapeJson(key)}\": \"${escapeJson(value)}\""
        }
    val json = "{\n$entries\n}\n"
    outputFile.writeText(json, Charsets.UTF_8)
}

private fun escapeJson(raw: String): String =
    buildString(raw.length) {
        for (ch in raw) {
            when (ch) {
                '\\' -> append("\\\\")
                '"' -> append("\\\"")
                '\n' -> append("\\n")
                '\r' -> append("\\r")
                '\t' -> append("\\t")
                else -> append(ch)
            }
        }
    }
