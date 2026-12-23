package com.blueair.android.safety

import kotlin.math.roundToInt

/**
 * Parses Blue Air command lines sent in `computer.commands`.
 */
sealed interface ParsedCommand {
    data class Move(val x: Int, val y: Int) : ParsedCommand
    data class Click(val x: Int, val y: Int, val button: String = "left", val count: Int = 1) : ParsedCommand
    data class DoubleClick(val x: Int, val y: Int) : ParsedCommand
    data class Drag(val x1: Int, val y1: Int, val x2: Int, val y2: Int) : ParsedCommand
    data class Scroll(val x: Int, val y: Int, val dx: Int, val dy: Int) : ParsedCommand
    data class TypeText(val text: String) : ParsedCommand
    data class TypeElement(val n: Int, val text: String) : ParsedCommand
    data class PressElement(val n: Int) : ParsedCommand
    data class FocusElement(val n: Int) : ParsedCommand
    data class PressKey(val keys: List<String>) : ParsedCommand
    data class HoldKey(val key: String) : ParsedCommand
    data class ReleaseKey(val key: String) : ParsedCommand
    data class Wait(val ms: Long) : ParsedCommand
    data class OpenApp(val target: String) : ParsedCommand
    data class NoInput(val verb: String, val raw: String) : ParsedCommand
}

object CommandParser {
    const val MAX_TYPE_CHARS = 2000
    const val MAX_WAIT_MS = 10_000L
    const val MAX_OPEN_CHARS = 200

    private val NO_INPUT_VERBS = setOf(
        "say", "done", "finish", "note", "task", "inspect", "point",
        "circle", "arrow", "highlight", "clear", "box", "ellipse",
        "line", "stroke", "step", "label", "card", "text", "pen",
        "marker", "erase", "answer", "ink",
    )

    private val ELEMENT_ID_REGEX = Regex("""^#(\d{1,6})(?:\s+(.*))?$""", RegexOption.DOT_MATCHES_ALL)

    fun parse(rawLine: String): Result<ParsedCommand> {
        val line = rawLine.trim()
        if (line.isEmpty()) return Result.failure(IllegalArgumentException("bad_command: empty line"))

        val verbEnd = line.indexOfFirst { !(it.isLetter() || it == '_') }.let { if (it < 0) line.length else it }
        if (verbEnd == 0) return Result.failure(IllegalArgumentException("bad_command: missing verb"))
        val rawVerb = line.substring(0, verbEnd).lowercase()
        val rest = line.substring(verbEnd).trim()
        val isRightClick = rawVerb == "rightclick" || rawVerb == "right_click"
        val verb = canonicalVerb(rawVerb)

        if (verb in NO_INPUT_VERBS) {
            return Result.success(ParsedCommand.NoInput(verb = verb, raw = line))
        }

        if (verb == "focus" || (verb in setOf("press", "click", "type") && rest.startsWith("#"))) {
            return parseElementCommand(verb, rest)
        }

        return when (verb) {
            "move" -> {
                val nums = parseNumbers(rest, 2) ?: return bad("move expects X Y")
                Result.success(ParsedCommand.Move(nums[0], nums[1]))
            }
            "click" -> parseClick(rest, defaultButton = if (isRightClick) "right" else "left")
            "double" -> {
                val nums = parseNumbers(rest, 2) ?: return bad("double expects X Y")
                Result.success(ParsedCommand.DoubleClick(nums[0], nums[1]))
            }
            "drag" -> {
                val nums = parseNumbers(rest, 4) ?: return bad("drag expects X1 Y1 X2 Y2")
                Result.success(ParsedCommand.Drag(nums[0], nums[1], nums[2], nums[3]))
            }
            "scroll" -> {
                val nums = parseNumbers(rest, 4) ?: return bad("scroll expects X Y DX DY")
                Result.success(ParsedCommand.Scroll(nums[0], nums[1], nums[2], nums[3]))
            }
            "type" -> {
                val text = unquote(rest.removePrefix(":").trim()).getOrElse { return bad(it.message ?: "bad text") }
                if (text.isEmpty() || text.length > MAX_TYPE_CHARS) {
                    return bad("type text length out of range")
                }
                Result.success(ParsedCommand.TypeText(text))
            }
            "press" -> {
                val keys = parseKeyCombo(rest).getOrElse { return bad(it.message ?: "bad key") }
                Result.success(ParsedCommand.PressKey(keys))
            }
            "hold" -> {
                val key = rest.lowercase().trim()
                if (key.isEmpty()) return bad("hold expects key")
                Result.success(ParsedCommand.HoldKey(key))
            }
            "release" -> {
                val key = rest.lowercase().trim()
                if (key.isEmpty()) return bad("release expects key")
                Result.success(ParsedCommand.ReleaseKey(key))
            }
            "wait" -> {
                val nums = parseNumbers(rest, 1) ?: return bad("wait expects MS")
                val ms = nums[0].toLong().coerceIn(0L, MAX_WAIT_MS)
                Result.success(ParsedCommand.Wait(ms))
            }
            "open" -> {
                val target = unquote(rest.removePrefix(":").trim()).getOrElse { return bad(it.message ?: "bad open") }.trim()
                if (target.isEmpty() || target.length > MAX_OPEN_CHARS) {
                    return bad("open target invalid")
                }
                Result.success(ParsedCommand.OpenApp(target))
            }
            "copy" -> Result.success(ParsedCommand.NoInput("copy", line))
            else -> bad("unknown verb $rawVerb")
        }
    }

    private fun parseElementCommand(verb: String, rest: String): Result<ParsedCommand> {
        val m = ELEMENT_ID_REGEX.matchEntire(rest) ?: return bad("bad element id")
        val n = m.groupValues[1].toIntOrNull()?.takeIf { it in 1..100_000 } ?: return bad("bad element id")
        val tail = m.groupValues[2].trim()
        return when (verb) {
            "press", "click" -> {
                if (tail.isNotEmpty()) return bad("unexpected arguments after #$n")
                Result.success(ParsedCommand.PressElement(n))
            }
            "focus" -> {
                if (tail.isNotEmpty()) return bad("unexpected arguments after #$n")
                Result.success(ParsedCommand.FocusElement(n))
            }
            "type" -> {
                val text = unquote(tail.removePrefix(":").trim()).getOrElse { return bad(it.message ?: "bad text") }
                if (text.isEmpty() || text.length > MAX_TYPE_CHARS) {
                    return bad("type #$n text length out of range")
                }
                Result.success(ParsedCommand.TypeElement(n, text))
            }
            else -> bad("unsupported element verb $verb")
        }
    }

    private fun parseClick(rest: String, defaultButton: String): Result<ParsedCommand> {
        val toks = rest.split(Regex("[\\s,]+")).filter { it.isNotEmpty() }
        if (toks.size < 2) return bad("click expects X Y")
        val x = toks[0].toDoubleOrNull()?.roundToInt() ?: return bad("click X invalid")
        val y = toks[1].toDoubleOrNull()?.roundToInt() ?: return bad("click Y invalid")
        var button = defaultButton
        var count = 1
        for (opt in toks.drop(2)) {
            when (opt.lowercase()) {
                "left" -> button = "left"
                "right" -> button = "right"
                "middle" -> button = "middle"
                "x1" -> count = 1
                "x2" -> count = 2
                "x3" -> count = 3
                else -> return bad("unknown click option $opt")
            }
        }
        return Result.success(ParsedCommand.Click(x, y, button, count))
    }

    private fun parseKeyCombo(rest: String): Result<List<String>> {
        val trimmed = rest.trim()
        if (trimmed.isEmpty()) return Result.failure(IllegalArgumentException("missing key"))
        if (!trimmed.contains('+')) {
            return Result.success(listOf(trimmed.split(Regex("\\s+")).first().lowercase()))
        }
        val compact = trimmed.filterNot { it.isWhitespace() }.lowercase()
        val parts = compact.split('+')
        if (parts.any { it.isEmpty() }) {
            return Result.failure(IllegalArgumentException("empty key in combo"))
        }
        return Result.success(parts)
    }

    private fun parseNumbers(rest: String, count: Int): List<Int>? {
        val toks = rest.split(Regex("[\\s,]+")).filter { it.isNotEmpty() }
        if (toks.size < count) return null
        val out = ArrayList<Int>(count)
        for (i in 0 until count) {
            val d = toks[i].toDoubleOrNull() ?: return null
            if (!d.isFinite()) return null
            out.add(d.roundToInt())
        }
        return out
    }

    private fun canonicalVerb(verb: String): String = when (verb) {
        "doubleclick", "double_click", "dblclick" -> "double"
        "rightclick", "right_click" -> "click"
        "mouse_move", "hover" -> "move"
        "key", "hotkey", "keypress" -> "press"
        "sleep" -> "wait"
        "finish" -> "done"
        "write" -> "type"
        else -> verb
    }

    fun unquote(input: String): Result<String> {
        val s = input.trim()
        if (s.isEmpty()) return Result.success("")
        val first = s.first()
        if (first != '"' && first != '\'') return Result.success(s)
        if (s.length < 2 || s.last() != first) {
            return Result.failure(IllegalArgumentException("unterminated string"))
        }
        val sb = StringBuilder(s.length)
        var i = 1
        val end = s.length - 1
        while (i < end) {
            val ch = s[i]
            if (ch == '\\' && i + 1 < end) {
                when (val nxt = s[i + 1]) {
                    'n' -> sb.append('\n')
                    't' -> sb.append('\t')
                    '"', '\'', '\\' -> sb.append(nxt)
                    else -> sb.append('\\').append(nxt)
                }
                i += 2
            } else {
                sb.append(ch)
                i += 1
            }
        }
        return Result.success(sb.toString())
    }

    private fun bad(msg: String): Result<ParsedCommand> =
        Result.failure(IllegalArgumentException("bad_command: $msg"))
}
