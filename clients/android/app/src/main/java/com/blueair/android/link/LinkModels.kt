@file:OptIn(kotlinx.serialization.ExperimentalSerializationApi::class)

package com.blueair.android.link

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonNames
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.decodeFromJsonElement
import kotlinx.serialization.json.encodeToJsonElement
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.net.URI
import java.net.URLDecoder
import java.net.URLEncoder
import java.nio.charset.StandardCharsets
import java.util.Locale

object LinkEvents {
    const val DEFAULT_LINK_PORT = 8766
    const val DEFAULT_UDP_DISCOVERY_PORT = 8767
    const val MDNS_SERVICE_TYPE = "_blueair._tcp."
    const val LINK_PATH = "/v1/link"

    const val LINK_PAIR = "link.pair"
    const val LINK_PAIRED = "link.paired"
    const val LINK_HELLO = "link.hello"
    const val LINK_COMMAND = "link.command"
    const val LINK_RESULT = "link.result"
    const val LINK_CONTEXT = "link.context"
    const val LINK_CLIPBOARD = "link.clipboard"
    const val LINK_STATUS = "link.status"
    const val LINK_STOP = "link.stop"
    const val LINK_PING = "link.ping"
    const val LINK_PONG = "link.pong"
    const val LINK_ERROR = "link.error"
}

@Serializable
data class PairingInfo(
    val host: String,
    val port: Int = LinkEvents.DEFAULT_LINK_PORT,
    val pin: String = "",
    @SerialName("device_id") val deviceId: String = "",
    @SerialName("device_name") val deviceName: String = "Windows PC",
    @SerialName("relay_url") val relayUrl: String = "",
) {
    fun toUri(): String {
        fun enc(v: String): String = URLEncoder.encode(v, StandardCharsets.UTF_8.name())
        val params = buildList {
            add("host=${enc(host)}")
            add("port=$port")
            if (pin.isNotEmpty()) add("pin=${enc(pin)}")
            if (deviceId.isNotEmpty()) add("id=${enc(deviceId)}")
            if (deviceName.isNotEmpty()) add("name=${enc(deviceName)}")
            if (relayUrl.isNotEmpty()) add("relay=${enc(relayUrl)}")
        }.joinToString("&")
        return "blueair://pair?$params"
    }

    fun webSocketUrl(preferRelay: Boolean = false): String {
        val relay = relayUrl.trim()
        if (preferRelay && relay.isNotEmpty()) {
            val base = if (relay.startsWith("ws://") || relay.startsWith("wss://")) relay else "wss://$relay"
            return if (base.endsWith(LinkEvents.LINK_PATH)) base else base.trimEnd('/') + LinkEvents.LINK_PATH
        }
        val formattedHost = if (host.contains(':') && !host.startsWith("[")) "[$host]" else host
        return "ws://$formattedHost:$port${LinkEvents.LINK_PATH}"
    }
}

object PairingUriParser {
    private val PIN_REGEX = Regex("^\\d{6}$")

    fun isValidPin(pin: String): Boolean = PIN_REGEX.matches(pin.trim())

    fun parse(rawUri: String): Result<PairingInfo> {
        val trimmed = rawUri.trim()
        if (trimmed.isEmpty()) {
            return Result.failure(IllegalArgumentException("Pairing URI is empty"))
        }
        // Support JSON QR payload produced by PairingInfo.to_qr_payload()
        if (trimmed.startsWith("{")) {
            return try {
                val obj = LinkJson.json.decodeFromString<JsonObject>(trimmed)
                val nestedUri = obj["uri"]?.jsonPrimitive?.content.orEmpty()
                if (nestedUri.isNotBlank()) {
                    return parse(nestedUri)
                }
                val host = obj["host"]?.jsonPrimitive?.content.orEmpty().trim()
                if (host.isEmpty()) {
                    return Result.failure(IllegalArgumentException("QR JSON missing host"))
                }
                val port = obj["port"]?.jsonPrimitive?.content?.toIntOrNull() ?: LinkEvents.DEFAULT_LINK_PORT
                if (port !in 1..65535) {
                    return Result.failure(IllegalArgumentException("Invalid port: $port"))
                }
                val pin = obj["pin"]?.jsonPrimitive?.content.orEmpty().trim()
                if (pin.isNotEmpty() && !isValidPin(pin)) {
                    return Result.failure(IllegalArgumentException("PIN must be 6 digits"))
                }
                val deviceId = (obj["id"] ?: obj["device_id"])?.jsonPrimitive?.content.orEmpty().trim()
                val deviceName = (obj["name"] ?: obj["device_name"])?.jsonPrimitive?.content.orEmpty()
                    .ifBlank { "Windows PC" }.trim()
                val relay = (obj["relay"] ?: obj["relay_url"])?.jsonPrimitive?.content.orEmpty().trim()
                Result.success(
                    PairingInfo(
                        host = host,
                        port = port,
                        pin = pin,
                        deviceId = deviceId,
                        deviceName = deviceName,
                        relayUrl = relay,
                    )
                )
            } catch (t: Throwable) {
                Result.failure(IllegalArgumentException("Invalid QR JSON payload: ${t.message}"))
            }
        }

        val uri = try {
            URI(trimmed)
        } catch (t: Throwable) {
            return Result.failure(IllegalArgumentException("Invalid pairing URI: ${t.message}"))
        }
        if (!uri.scheme.equals("blueair", ignoreCase = true) || !uri.host.equals("pair", ignoreCase = true)) {
            return Result.failure(IllegalArgumentException("Expected blueair://pair URI"))
        }
        val query = parseQuery(uri.rawQuery.orEmpty())
        val host = query["host"].orEmpty().trim()
        if (host.isEmpty()) {
            return Result.failure(IllegalArgumentException("Pairing URI missing host"))
        }
        val port = query["port"]?.toIntOrNull() ?: LinkEvents.DEFAULT_LINK_PORT
        if (port !in 1..65535) {
            return Result.failure(IllegalArgumentException("Invalid port: $port"))
        }
        val pin = query["pin"].orEmpty().trim()
        if (pin.isNotEmpty() && !isValidPin(pin)) {
            return Result.failure(IllegalArgumentException("PIN must be 6 digits"))
        }
        val deviceId = query["id"].orEmpty().ifBlank { query["device_id"].orEmpty() }.trim()
        val deviceName = query["name"].orEmpty().ifBlank { query["device_name"].orEmpty() }.ifBlank { "Windows PC" }.trim()
        val relay = query["relay"].orEmpty().ifBlank { query["relay_url"].orEmpty() }.trim()

        return Result.success(
            PairingInfo(
                host = host,
                port = port,
                pin = pin,
                deviceId = deviceId,
                deviceName = deviceName,
                relayUrl = relay,
            )
        )
    }

    private fun parseQuery(rawQuery: String): Map<String, String> {
        if (rawQuery.isBlank()) return emptyMap()
        val out = LinkedHashMap<String, String>()
        for (pair in rawQuery.split('&')) {
            if (pair.isEmpty()) continue
            val idx = pair.indexOf('=')
            val rawKey = if (idx >= 0) pair.substring(0, idx) else pair
            val rawVal = if (idx >= 0) pair.substring(idx + 1) else ""
            val key = URLDecoder.decode(rawKey, StandardCharsets.UTF_8.name())
            val value = URLDecoder.decode(rawVal, StandardCharsets.UTF_8.name())
            out[key] = value
        }
        return out
    }
}

enum class DeviceTarget {
    LOCAL,
    PC,
    ANDROID,
}

enum class RouteKind {
    COMMAND,
    CLIPBOARD,
}

data class RoutedCommand(
    val target: DeviceTarget,
    val kind: RouteKind,
    val originalText: String,
    val normalizedAction: String,
)

/**
 * Cross-device Hinglish / Hindi / English command router for Blue Air Link.
 */
object LinkRouter {
    private val PC_PREFIXES = listOf(
        Regex("^(?:on\\s+(?:my\\s+)?pc|pc\\s+(?:pe|par|per|me|mein)|computer\\s+(?:pe|par|per)|laptop\\s+(?:pe|par|per)|windows\\s+(?:pe|par|per)|पीसी\\s+पर|कंप्यूटर\\s+पर|लैपटॉप\\s+पर)\\s+(.+)$", RegexOption.IGNORE_CASE),
        Regex("^(.+?)\\s+(?:on\\s+(?:my\\s+)?pc|pc\\s+(?:pe|par|per|me|mein)|पीसी\\s+पर)$", RegexOption.IGNORE_CASE),
    )

    private val PHONE_PREFIXES = listOf(
        Regex("^(?:on\\s+(?:my\\s+)?(?:phone|mobile|android)|(?:phone|mobile|android)\\s+(?:pe|par|per|me|mein)|फोन\\s+पर|मोबाइल\\s+पर)\\s+(.+)$", RegexOption.IGNORE_CASE),
        Regex("^(.+?)\\s+(?:on\\s+(?:my\\s+)?(?:phone|mobile|android)|(?:phone|mobile|android)\\s+(?:pe|par|per)|फोन\\s+पर)$", RegexOption.IGNORE_CASE),
    )

    private val CLIPBOARD_REGEX = Regex(
        "(?:clipboard|क्लिक?बोर्ड|क्लिपबोर्ड).*(?:bhejo|send|sync|share|भेजो)|(?:bhejo|send|sync|share|भेजो).*clipboard",
        RegexOption.IGNORE_CASE,
    )

    fun routeCommand(
        rawText: String,
        localPlatform: String = "android",
    ): RoutedCommand {
        val text = rawText.trim()
        val isClipboard = CLIPBOARD_REGEX.containsMatchIn(text)

        for (regex in PC_PREFIXES) {
            val m = regex.matchEntire(text)
            if (m != null) {
                val body = m.groupValues[1].trim()
                return RoutedCommand(
                    target = DeviceTarget.PC,
                    kind = if (isClipboard) RouteKind.CLIPBOARD else RouteKind.COMMAND,
                    originalText = text,
                    normalizedAction = normalizeHinglishAction(body),
                )
            }
        }

        for (regex in PHONE_PREFIXES) {
            val m = regex.matchEntire(text)
            if (m != null) {
                val body = m.groupValues[1].trim()
                return RoutedCommand(
                    target = DeviceTarget.ANDROID,
                    kind = if (isClipboard) RouteKind.CLIPBOARD else RouteKind.COMMAND,
                    originalText = text,
                    normalizedAction = normalizeHinglishAction(body),
                )
            }
        }

        val defaultTarget = if (localPlatform.equals("android", ignoreCase = true)) {
            DeviceTarget.LOCAL
        } else {
            DeviceTarget.PC
        }
        return RoutedCommand(
            target = defaultTarget,
            kind = if (isClipboard) RouteKind.CLIPBOARD else RouteKind.COMMAND,
            originalText = text,
            normalizedAction = normalizeHinglishAction(text),
        )
    }

    fun normalizeHinglishAction(action: String): String {
        val trimmed = action.trim()
        if (trimmed.isEmpty()) return ""
        val openSuffix = Regex("^(.+?)\\s+(?:kholo|khol\\s+do|open\\s+karo|chalao|chala\\s+do|खोलो|चलाओ)$", RegexOption.IGNORE_CASE)
        openSuffix.matchEntire(trimmed)?.let { m ->
            return "open \"${m.groupValues[1].trim()}\""
        }
        val openPrefix = Regex("^(?:kholo|open|खोलो)\\s+(.+)$", RegexOption.IGNORE_CASE)
        openPrefix.matchEntire(trimmed)?.let { m ->
            val target = m.groupValues[1].trim().trim('"', '\'')
            return "open \"$target\""
        }
        val lower = trimmed.lowercase(Locale.ROOT)
        return when {
            lower in setOf("peeche jao", "wapas jao", "back jao", "पीछे जाओ", "वापस जाओ") -> "press back"
            lower in setOf("home jao", "home screen", "होम जाओ") -> "press home"
            lower in setOf("neeche scroll karo", "scroll down", "नीचे स्क्रॉल करो") -> "scroll 500 900 0 -500"
            lower in setOf("upar scroll karo", "scroll up", "ऊपर स्क्रॉल करो") -> "scroll 500 500 0 500"
            else -> trimmed
        }
    }
}

object LinkJson {
    val json = Json {
        encodeDefaults = true
        explicitNulls = false
        ignoreUnknownKeys = true
    }

    /**
     * Encodes a flat Link frame `{"type": "<event>", ...fields}` matching `src/blueair/link/protocol.py` (`build_link_frame`).
     */
    inline fun <reified T> encode(
        type: String,
        data: T,
        id: String? = null,
        ts: Double? = null,
    ): String {
        val payload = json.encodeToJsonElement(data).jsonObject
        val flat = buildJsonObject {
            put("type", JsonPrimitive(type))
            if (id != null) put("id", JsonPrimitive(id))
            if (ts != null) put("ts", JsonPrimitive(ts))
            for ((k, v) in payload) {
                if (k != "type") put(k, v)
            }
        }
        return json.encodeToString(JsonObject.serializer(), flat)
    }

    /**
     * Decodes either a flat Link frame `{"type": ..., ...fields}` or an enveloped frame `{"type": ..., "data": {...}}`.
     */
    inline fun <reified T> decodePayload(envelope: LinkEnvelope, rawObj: JsonObject): T {
        val source = if (envelope.data.isNotEmpty()) envelope.data else rawObj
        return json.decodeFromJsonElement(source)
    }
}

@Serializable
data class LinkEnvelope(
    val type: String = "",
    val id: String? = null,
    val ts: Double? = null,
    val data: JsonObject = buildJsonObject {},
)

@Serializable
data class LinkPairRequest(
    @SerialName("device_id") val deviceId: String,
    @SerialName("device_name") val deviceName: String,
    val platform: String = "android",
    val pin: String,
)

@Serializable
data class LinkPairedResponse(
    @SerialName("session_token") val sessionToken: String = "",
    @SerialName("device_id") val deviceId: String = "",
    @SerialName("device_name") val deviceName: String = "",
    @SerialName("peer_id") val peerId: String = "",
    val ok: Boolean = true,
    val paired: Boolean = true,
)

@Serializable
data class LinkHello(
    @SerialName("device_id") val deviceId: String,
    @SerialName("device_name") val deviceName: String,
    val platform: String = "android",
    @SerialName("session_token") val sessionToken: String,
)

@Serializable
data class LinkCommand(
    @SerialName("command_id")
    @JsonNames("cmd_id")
    val commandId: String = "",
    val text: String = "",
    @SerialName("source_device") val sourceDevice: String = "",
    @SerialName("target_device") val targetDevice: String = "",
    val language: String = "",
)

@Serializable
data class LinkResult(
    @SerialName("command_id")
    @JsonNames("cmd_id")
    val commandId: String = "",
    val ok: Boolean = false,
    val message: String = "",
    val error: String = "",
    @SerialName("device_id") val deviceId: String = "",
)

@Serializable
data class LinkContextMessage(
    val role: String,
    val text: String,
    val ts: Double = 0.0,
    @SerialName("source_device") val sourceDevice: String = "",
)

@Serializable
data class LinkContextPayload(
    val messages: List<LinkContextMessage> = emptyList(),
    val role: String? = null,
    val text: String? = null,
    val ts: Double? = null,
    @SerialName("source_device") val sourceDevice: String? = null,
)

@Serializable
data class LinkClipboardPayload(
    val text: String = "",
    val mime: String = "text/plain",
    @SerialName("source_device")
    @JsonNames("device_id")
    val sourceDevice: String = "",
    val ts: Double = 0.0,
)

@Serializable
data class LinkStatusPayload(
    @SerialName("device_id") val deviceId: String = "",
    @SerialName("device_name") val deviceName: String = "",
    val platform: String = "android",
    val mode: String = "dry-run",
    val paired: Boolean = false,
    val authenticated: Boolean? = null,
    val active: Boolean = false,
    val stopped: Boolean? = null,
)

@Serializable
data class LinkStopPayload(
    val reason: String = "user_stop",
    @SerialName("source_device")
    @JsonNames("device_id")
    val sourceDevice: String = "",
)

@Serializable
data class LinkPingPayload(
    val ts: Double = 0.0,
)

@Serializable
data class LinkErrorPayload(
    val code: String = "link_error",
    val message: String = "",
)
