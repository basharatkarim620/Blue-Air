package com.blueair.android.link

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import java.util.UUID
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference
import kotlin.math.min

/**
 * WebSocket client for Blue Air Link (`/v1/link`) supporting:
 * - `link.pair` (6-digit PIN) -> `link.paired` (`session_token` cached securely)
 * - `link.hello` (reconnect with cached `session_token`)
 * - `link.ping` / `link.pong` heartbeat keepalive + automatic exponential-backoff reconnect
 * - `link.command` / `link.result` (cross-device PC <-> Android execution)
 * - `link.context` (shared conversation history)
 * - `link.clipboard` (two-way clipboard sync)
 * - `link.status` & `link.stop`
 */
class LinkClient(
    private val deviceId: String,
    private val deviceName: String,
    private val okHttpClient: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .pingInterval(20, TimeUnit.SECONDS)
        .build(),
    private val listener: Listener,
) {
    companion object {
        private const val HEARTBEAT_INTERVAL_MS = 15_000L
        private const val INITIAL_BACKOFF_MS = 1_000L
        private const val MAX_BACKOFF_MS = 30_000L
    }

    interface Listener {
        fun onPaired(response: LinkPairedResponse) {}
        fun onConnected() {}
        fun onDisconnected(reason: String) {}
        fun onCommand(command: LinkCommand) {}
        fun onResult(result: LinkResult) {}
        fun onContext(context: LinkContextPayload) {}
        fun onClipboard(clipboard: LinkClipboardPayload) {}
        fun onStatus(status: LinkStatusPayload) {}
        fun onStop(stop: LinkStopPayload) {}
        fun onError(error: LinkErrorPayload) {}
    }

    private val clientScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val activeSocket = AtomicReference<WebSocket?>(null)
    private val manualDisconnect = AtomicBoolean(false)

    private var heartbeatJob: Job? = null
    private var reconnectJob: Job? = null

    @Volatile
    private var lastUrl: String = ""

    @Volatile
    private var cachedSessionToken: String = ""

    @Volatile
    private var pendingPin: String = ""

    @Volatile
    private var reconnectAttempts: Int = 0

    @Volatile
    var isPaired: Boolean = false
        private set

    fun isConnected(): Boolean = activeSocket.get() != null

    fun connectWithPin(url: String, pin: String) {
        manualDisconnect.set(false)
        pendingPin = pin.trim()
        cachedSessionToken = ""
        reconnectAttempts = 0
        connectInternal(url = url, pin = pendingPin, sessionToken = null)
    }

    fun connectWithToken(url: String, sessionToken: String) {
        manualDisconnect.set(false)
        pendingPin = ""
        cachedSessionToken = sessionToken.trim()
        reconnectAttempts = 0
        connectInternal(url = url, pin = null, sessionToken = cachedSessionToken)
    }

    private fun connectInternal(url: String, pin: String?, sessionToken: String?) {
        stopBackgroundJobs()
        closeSocketOnly("reconnecting")
        isPaired = false

        val normalizedUrl = normalizeLinkUrl(url)
        lastUrl = normalizedUrl
        val request = try {
            Request.Builder().url(normalizedUrl).build()
        } catch (t: Throwable) {
            listener.onError(LinkErrorPayload("invalid_address", "Check the PC address and port. Use an IP such as 192.168.1.20."))
            listener.onDisconnected("Invalid PC address")
            return
        }

        val ws = okHttpClient.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                if (activeSocket.get() !== webSocket) return
                reconnectAttempts = 0
                listener.onConnected()
                startHeartbeat()
                if (!pin.isNullOrEmpty()) {
                    sendEnvelope(
                        LinkEvents.LINK_PAIR,
                        LinkPairRequest(
                            deviceId = deviceId,
                            deviceName = deviceName,
                            platform = "android",
                            pin = pin,
                        ),
                        webSocket,
                    )
                } else if (!sessionToken.isNullOrEmpty()) {
                    sendEnvelope(
                        LinkEvents.LINK_HELLO,
                        LinkHello(
                            deviceId = deviceId,
                            deviceName = deviceName,
                            platform = "android",
                            sessionToken = sessionToken,
                        ),
                        webSocket,
                    )
                }
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                if (activeSocket.get() !== webSocket) return
                handleIncoming(text)
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(1000, null)
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                if (activeSocket.compareAndSet(webSocket, null)) {
                    heartbeatJob?.cancel()
                    isPaired = false
                    listener.onDisconnected(reason.ifBlank { "Closed ($code)" })
                    scheduleReconnectIfEligible()
                }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                if (activeSocket.compareAndSet(webSocket, null)) {
                    heartbeatJob?.cancel()
                    isPaired = false
                    listener.onError(LinkErrorPayload("connection", t.message ?: "Link connection failed"))
                    listener.onDisconnected(t.message ?: "Connection failed")
                    scheduleReconnectIfEligible()
                }
            }
        })
        activeSocket.set(ws)
    }

    fun disconnect(reason: String = "user_disconnect") {
        manualDisconnect.set(true)
        stopBackgroundJobs()
        isPaired = false
        closeSocketOnly(reason)
    }

    fun shutdown() {
        disconnect("app_exit")
        clientScope.cancel()
    }

    private fun closeSocketOnly(reason: String) {
        activeSocket.getAndSet(null)?.close(1000, reason.take(120))
    }

    private fun stopBackgroundJobs() {
        heartbeatJob?.cancel()
        heartbeatJob = null
        reconnectJob?.cancel()
        reconnectJob = null
    }

    private fun startHeartbeat() {
        heartbeatJob?.cancel()
        heartbeatJob = clientScope.launch {
            while (isActive && activeSocket.get() != null) {
                delay(HEARTBEAT_INTERVAL_MS)
                if (activeSocket.get() != null) {
                    sendEnvelope(
                        LinkEvents.LINK_PING,
                        LinkPingPayload(ts = System.currentTimeMillis() / 1000.0),
                    )
                }
            }
        }
    }

    private fun scheduleReconnectIfEligible() {
        if (manualDisconnect.get() || lastUrl.isBlank()) return
        val token = cachedSessionToken
        if (token.isBlank()) return
        if (reconnectJob?.isActive == true) return
        reconnectJob = clientScope.launch {
            val attempt = reconnectAttempts++
            val shift = min(attempt, 5)
            val delayMs = min(INITIAL_BACKOFF_MS shl shift, MAX_BACKOFF_MS)
            delay(delayMs)
            if (!manualDisconnect.get() && activeSocket.get() == null && cachedSessionToken.isNotBlank()) {
                connectInternal(url = lastUrl, pin = null, sessionToken = cachedSessionToken)
            }
        }
    }

    fun sendCommand(text: String, targetDevice: String = "pc", language: String = ""): String? {
        val cmdId = "lnk_${UUID.randomUUID().toString().take(8)}"
        val ok = sendEnvelope(
            LinkEvents.LINK_COMMAND,
            LinkCommand(
                commandId = cmdId,
                text = text,
                sourceDevice = deviceId,
                targetDevice = targetDevice,
                language = language,
            ),
        )
        return if (ok) cmdId else null
    }

    fun sendResult(commandId: String, ok: Boolean, message: String): Boolean {
        return sendEnvelope(
            LinkEvents.LINK_RESULT,
            LinkResult(commandId = commandId, ok = ok, message = message, deviceId = deviceId),
        )
    }

    fun sendClipboard(text: String): Boolean {
        if (text.isEmpty()) return false
        return sendEnvelope(
            LinkEvents.LINK_CLIPBOARD,
            LinkClipboardPayload(
                text = text,
                sourceDevice = deviceId,
                ts = System.currentTimeMillis() / 1000.0,
            ),
        )
    }

    fun sendContext(role: String, text: String): Boolean {
        val ts = System.currentTimeMillis() / 1000.0
        val msg = LinkContextMessage(role = role, text = text, ts = ts, sourceDevice = deviceId)
        return sendEnvelope(
            LinkEvents.LINK_CONTEXT,
            LinkContextPayload(
                messages = listOf(msg),
                role = role,
                text = text,
                ts = ts,
                sourceDevice = deviceId,
            ),
        )
    }

    fun sendStatus(mode: String, active: Boolean): Boolean {
        return sendEnvelope(
            LinkEvents.LINK_STATUS,
            LinkStatusPayload(
                deviceId = deviceId,
                deviceName = deviceName,
                platform = "android",
                mode = mode,
                paired = isPaired,
                active = active,
            ),
        )
    }

    fun sendStop(reason: String = "android_stop_button"): Boolean {
        return sendEnvelope(
            LinkEvents.LINK_STOP,
            LinkStopPayload(reason = reason, sourceDevice = deviceId),
        )
    }

    internal fun handleIncoming(rawText: String) {
        try {
            val rawObj = LinkJson.json.decodeFromString<JsonObject>(rawText)
            val env = LinkJson.json.decodeFromString<LinkEnvelope>(rawText)
            val type = env.type.ifBlank { rawObj["type"]?.jsonPrimitive?.content.orEmpty() }
            when (type) {
                LinkEvents.LINK_PAIRED -> {
                    val paired = LinkJson.decodePayload<LinkPairedResponse>(env, rawObj)
                    if (paired.sessionToken.isNotBlank()) {
                        cachedSessionToken = paired.sessionToken
                        pendingPin = ""
                    }
                    isPaired = paired.ok && paired.paired
                    listener.onPaired(paired)
                }
                LinkEvents.LINK_COMMAND -> {
                    listener.onCommand(LinkJson.decodePayload(env, rawObj))
                }
                LinkEvents.LINK_RESULT -> {
                    val res = LinkJson.decodePayload<LinkResult>(env, rawObj)
                    if (!res.ok && (res.error == "invalid_pin" || res.error == "unauthenticated")) {
                        // Do not spin reconnecting with invalid credentials
                        manualDisconnect.set(true)
                        cachedSessionToken = ""
                        listener.onError(LinkErrorPayload(res.error, res.message.ifBlank { res.error }))
                    } else {
                        listener.onResult(res)
                    }
                }
                LinkEvents.LINK_CONTEXT -> {
                    listener.onContext(LinkJson.decodePayload(env, rawObj))
                }
                LinkEvents.LINK_CLIPBOARD -> {
                    listener.onClipboard(LinkJson.decodePayload(env, rawObj))
                }
                LinkEvents.LINK_STATUS -> {
                    val status = LinkJson.decodePayload<LinkStatusPayload>(env, rawObj)
                    if (status.paired || status.authenticated == true) {
                        isPaired = true
                    }
                    listener.onStatus(status)
                }
                LinkEvents.LINK_STOP -> {
                    listener.onStop(LinkJson.decodePayload(env, rawObj))
                }
                LinkEvents.LINK_PING -> {
                    sendEnvelope(
                        LinkEvents.LINK_PONG,
                        LinkPingPayload(ts = System.currentTimeMillis() / 1000.0),
                    )
                }
                LinkEvents.LINK_PONG -> {
                    // Heartbeat acknowledged
                }
                LinkEvents.LINK_ERROR -> {
                    listener.onError(LinkJson.decodePayload(env, rawObj))
                }
            }
        } catch (t: Throwable) {
            listener.onError(LinkErrorPayload("decode_error", t.message ?: "Malformed Link message"))
        }
    }

    private inline fun <reified T> sendEnvelope(
        type: String,
        data: T,
        webSocket: WebSocket? = activeSocket.get(),
    ): Boolean {
        val ws = webSocket ?: return false
        val encoded = LinkJson.encode(
            type = type,
            data = data,
            id = "lnk_${UUID.randomUUID().toString().take(12)}",
            ts = System.currentTimeMillis() / 1000.0,
        )
        return ws.send(encoded)
    }

    private fun normalizeLinkUrl(raw: String): String {
        val trimmed = raw.trim()
        val withScheme = if (trimmed.startsWith("ws://") || trimmed.startsWith("wss://")) {
            trimmed
        } else {
            "ws://$trimmed"
        }
        return if (withScheme.endsWith(LinkEvents.LINK_PATH)) {
            withScheme
        } else {
            withScheme.trimEnd('/') + LinkEvents.LINK_PATH
        }
    }
}
