package com.horizon.core.network

/** JSON string encoding for wire and outbox payloads (Step 3.2:2 / Batch B002, R-007). */
object JsonString {
    /** Encodes a single JSON string (Step 3.2:2 / Batch B002, R-007). */
    fun encode(value: String): String =
        buildString {
            append('"')
            value.forEach { character ->
                when {
                    character == '"' || character == '\\' -> append('\\').append(character)
                    character.code < FIRST_PRINTABLE || character.isSurrogate() ->
                        append("\\u").append(character.code.toString(HEX_RADIX).padStart(UNICODE_DIGITS, '0'))
                    else -> append(character)
                }
            }
            append('"')
        }

    /** Decodes a single JSON string without reporting its contents (Step 3.2:2 / Batch B002, R-007). */
    fun decode(value: String): String =
        buildString {
            require(value.length >= 2 && value.first() == '"' && value.last() == '"')
            var index = 1
            val end = value.lastIndex
            while (index < end) {
                val character = value[index++]
                if (character == '\\') {
                    require(index < end)
                    val escape = value[index++]
                    if (escape == 'u') {
                        require(index + UNICODE_DIGITS <= end)
                        val digits = value.substring(index, index + UNICODE_DIGITS)
                        require(digits.all { it in '0'..'9' || it in 'a'..'f' || it in 'A'..'F' })
                        append((digits.toIntOrNull(HEX_RADIX) ?: error("Invalid JSON escape")).toChar())
                        index += UNICODE_DIGITS
                    } else {
                        append(decodeEscape(escape))
                    }
                } else {
                    require(character != '"' && character.code >= FIRST_PRINTABLE)
                    append(character)
                }
            }
        }

    private fun decodeEscape(escape: Char): Char =
        when (escape) {
            '"', '\\', '/' -> escape
            'b' -> '\b'
            'f' -> '\u000c'
            'n' -> '\n'
            'r' -> '\r'
            't' -> '\t'
            else -> error("Invalid JSON escape")
        }

    private const val FIRST_PRINTABLE = 32
    private const val HEX_RADIX = 16
    private const val UNICODE_DIGITS = 4
}
