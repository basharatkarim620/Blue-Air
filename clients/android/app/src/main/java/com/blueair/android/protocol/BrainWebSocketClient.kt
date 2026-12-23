package com.blueair.android.protocol

import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import java.util.UUID
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicLong
import java.util.concurrent.atomic.AtomicReference

/**
 * OkHttp WebSocket client for `/v1/session` implementing the Blue Air client-brain protocol v1.
 */
class BrainWebSocketClient(
    private val okHttpClient: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .pingInterval(20, TimeUnit.SECONDS)
        .build(),
    private val listener: Listener,
) {
    interface Listener {
        fun onConnected(sessionCreated: SessionCreated) {}
        fun onDisconnected(reason: String) {}
        fun onLabelUpdated(label: LabelUpdated) {}
        fun onCommands(commands: Commands) {}
        fun onConfirmRequest(request: ConfirmRequest) {}
        fun onAxQuery(query: AXQuery) {}
        fun onSay(say: Say) {}
        fun onTaskUpdated(task: TaskUpdated) {}
        fun onInkDraw(ink: InkDraw) {}
        fun onSafetyEvent(event: SafetyEvent, started: Boolean) {}
        fun onClockReport(report: ClockReport) {}
        fun onLiveState(state: LiveState) {}
        fun onLiveTranscript(transcript: LiveTranscript) {}
        fun onLiveActivity(activity: LiveActivity) {}
        fun onVoiceOut(frame: MediaCodec.DecodedMediaFrame) {}
        fun onError(error: ErrorPayload) {}
    }

    private val activeSocket = AtomicReference<WebSocket?>(null)
    private val sessionIdRef = AtomicReference<String?>(null)
    private val sessionStartNanos = AtomicLong(System.nanoTime())
    private val audioSeq = AtomicLong(0L)
    private val frameSeq = AtomicLong(0L)

    @Volatile
    var currentConfig: SessionCreate = SessionCreate()
        private set

    fun sessionClockSeconds(): Double {
        val elapsed = (System.nanoTime() - sessionStartNanos.get()).coerceAtLeast(0L)
        return elapsed / 1_000_000_000.0
    }

    fun isConnected(): Boolean = activeSocket.get() != null

    fun connect(url: String, sessionCreate: SessionCreate) {
        disconnect("reconnecting")
        currentConfig = sessionCreate
        sessionStartNanos.set(System.nanoTime())
        audioSeq.set(0L)
        frameSeq.set(0L)
        sessionIdRef.set(null)

        val request = Request.Builder()
            .url(normalizeSessionUrl(url))
            .build()

        val ws = okHttpClient.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                if (activeSocket.get() !== webSocket) return
                sendEnvelope(
                    type = ProtocolEvents.SESSION_CREATE,
                    data = currentConfig,
                    webSocket = webSocket,
                )
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                if (activeSocket.get() !== webSocket) return
                handleTextMessage(text)
            }

            override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                if (activeSocket.get() !== webSocket) return
                try {
                    val frame = MediaCodec.decode(bytes.toByteArray())
                    if (frame.kind == MediaCodec.MediaKind.VOICE_OUT) {
                        listener.onVoiceOut(frame)
                    }
                } catch (t: Throwable) {
                    listener.onError(ErrorPayload("media_decode", t.message ?: "Malformed binary frame"))
                }
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(1000, null)
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                if (activeSocket.compareAndSet(webSocket, null)) {
                    sessionIdRef.set(null)
                    listener.onDisconnected(reason.ifBlank { "Closed ($code)" })
                }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                if (activeSocket.compareAndSet(webSocket, null)) {
                    sessionIdRef.set(null)
                    listener.onError(ErrorPayload("connection", t.message ?: "WebSocket failure"))
                    listener.onDisconnected(t.message ?: "Connection failed")
                }
            }
        })
        activeSocket.set(ws)
    }

    fun disconnect(reason: String = "client_disconnect") {
        val existing = activeSocket.getAndSet(null)
        sessionIdRef.set(null)
        existing?.close(1000, reason.take(120))
    }

    fun sendText(text: String, spoken: Boolean = false): Boolean {
        val clean = text.trim()
        if (clean.isEmpty()) return false
        return sendEnvelope(
            ProtocolEvents.INPUT_TEXT_APPEND,
            InputTextAppend(text = clean, spoken = if (spoken) true else null),
        )
    }

    fun sendAudioChunk(pcm16Le: ByteArray): Boolean {
        val ws = activeSocket.get() ?: return false
        if (pcm16Le.isEmpty() || (pcm16Le.size and 1) != 0) return false
        val seq = audioSeq.incrementAndGet()
        val packet = MediaCodec.encode(
            kind = MediaCodec.MediaKind.AUDIO_IN,
            ts = sessionClockSeconds(),
            seq = seq,
            payload = pcm16Le,
        )
        return ws.send(packet.toByteString())
    }

    fun sendAudioEnd(): Boolean {
        return sendEmptyEnvelope(ProtocolEvents.INPUT_AUDIO_END)
    }

    /**
     * Streams a JPEG screen frame (`kind = 1`) followed immediately by `media.frame.meta`.
     * Enforces monotonic frame `seq` and `captured <= frameTs`.
     */
    fun sendScreenFrame(
        jpegBytes: ByteArray,
        width: Int,
        height: Int,
        displayId: Long,
        scale: Double,
        capturedTs: Double = sessionClockSeconds(),
    ): Long? {
        val ws = activeSocket.get() ?: return null
        if (jpegBytes.isEmpty()) return null
        val seq = frameSeq.incrementAndGet()
        val frameTs = maxOf(capturedTs, sessionClockSeconds())
        val packet = MediaCodec.encode(
            kind = MediaCodec.MediaKind.SCREEN_FRAME,
            ts = frameTs,
            seq = seq,
            payload = jpegBytes,
        )
        if (!ws.send(packet.toByteString())) return null
        sendEnvelope(
            ProtocolEvents.MEDIA_FRAME_META,
            FrameMeta(
                seq = seq,
                width = width,
                height = height,
                display = displayId,
                scale = scale,
                captured = capturedTs.coerceAtMost(frameTs),
            ),
            webSocket = ws,
        )
        return seq
    }

    fun sendCommandResults(results: List<CommandResult>): Boolean {
        if (results.isEmpty()) return true
        return sendEnvelope(ProtocolEvents.COMPUTER_COMMAND_RESULTS, CommandResults(results))
    }

    fun sendInputNack(
        scope: String = "escape",
        cmdIds: List<String> = emptyList(),
        released: List<String> = emptyList(),
    ): Boolean {
        return sendEnvelope(
            ProtocolEvents.COMPUTER_INPUT_NACK,
            InputNack(scope = scope, cmdIds = cmdIds, released = released),
        )
    }

    fun sendConfirmReply(confirmId: String, approved: Boolean): Boolean {
        return sendEnvelope(
            ProtocolEvents.CONFIRM_REPLY,
            ConfirmReply(confirmId = confirmId, approved = approved),
        )
    }

    fun sendClientState(state: ClientState): Boolean {
        return sendEnvelope(ProtocolEvents.CLIENT_STATE, state)
    }

    fun sendAxResult(result: AXResult): Boolean {
        return sendEnvelope(ProtocolEvents.AX_RESULT, result)
    }

    fun sendAxElements(elements: AXElements): Boolean {
        if (currentConfig.targetApp.isNullOrBlank()) return false
        return sendEnvelope(ProtocolEvents.AX_ELEMENTS, elements)
    }

    fun sendMemory(text: String): Boolean {
        return sendEnvelope(ProtocolEvents.MEMORY_SET, MemorySet(text.take(2000)))
    }

    private inline fun <reified T> sendEnvelope(
        type: String,
        data: T,
        webSocket: WebSocket? = activeSocket.get(),
    ): Boolean {
        val ws = webSocket ?: return false
        val encoded = ProtocolJson.encodeEnvelope(
            type = type,
            data = data,
            id = "evt_${UUID.randomUUID().toString().replace("-", "")}",
            session = sessionIdRef.get(),
            ts = sessionClockSeconds(),
        )
        return ws.send(encoded)
    }

    private fun sendEmptyEnvelope(
        type: String,
        webSocket: WebSocket? = activeSocket.get(),
    ): Boolean {
        val ws = webSocket ?: return false
        val encoded = ProtocolJson.encodeEmptyEnvelope(
            type = type,
            id = "evt_${UUID.randomUUID().toString().replace("-", "")}",
            session = sessionIdRef.get(),
            ts = sessionClockSeconds(),
        )
        return ws.send(encoded)
    }

    internal fun handleTextMessage(rawText: String) {
        try {
            val env = ProtocolJson.json.decodeFromString<Envelope>(rawText)
            when (env.type) {
                ProtocolEvents.SESSION_CREATED -> {
                    val created = ProtocolJson.decodeData<SessionCreated>(env)
                    sessionIdRef.set(created.session)
                    listener.onConnected(created)
                }
                ProtocolEvents.COMPUTER_LABEL_UPDATED -> {
                    listener.onLabelUpdated(ProtocolJson.decodeData(env))
                }
                ProtocolEvents.COMPUTER_COMMANDS -> {
                    listener.onCommands(ProtocolJson.decodeData(env))
                }
                ProtocolEvents.COMPUTER_SAFETY_STARTED -> {
                    listener.onSafetyEvent(ProtocolJson.decodeData(env), started = true)
                }
                ProtocolEvents.COMPUTER_SAFETY_FINISHED -> {
                    listener.onSafetyEvent(ProtocolJson.decodeData(env), started = false)
                }
                ProtocolEvents.CONFIRM_REQUEST -> {
                    listener.onConfirmRequest(ProtocolJson.decodeData(env))
                }
                ProtocolEvents.AX_QUERY -> {
                    listener.onAxQuery(ProtocolJson.decodeData(env))
                }
                ProtocolEvents.SAY -> {
                    listener.onSay(ProtocolJson.decodeData(env))
                }
                ProtocolEvents.TASK_UPDATED -> {
                    listener.onTaskUpdated(ProtocolJson.decodeData(env))
                }
                ProtocolEvents.INK_DRAW -> {
                    listener.onInkDraw(ProtocolJson.decodeData(env))
                }
                ProtocolEvents.CLOCK_REPORT -> {
                    listener.onClockReport(ProtocolJson.decodeData(env))
                }
                ProtocolEvents.ERROR -> {
                    listener.onError(ProtocolJson.decodeData(env))
                }
                ProtocolEvents.LIVE_STATE -> {
                    listener.onLiveState(ProtocolJson.decodeData(env))
                }
                ProtocolEvents.LIVE_TRANSCRIPT -> {
                    listener.onLiveTranscript(ProtocolJson.decodeData(env))
                }
                ProtocolEvents.LIVE_ACTIVITY -> {
                    listener.onLiveActivity(ProtocolJson.decodeData(env))
                }
            }
        } catch (t: Throwable) {
            listener.onError(ErrorPayload("protocol_decode", t.message ?: "Failed to decode brain event"))
        }
    }

    private fun normalizeSessionUrl(raw: String): String {
        val trimmed = raw.trim()
        if (trimmed.isEmpty()) return ProtocolEvents.DEFAULT_URL
        val withScheme = if (trimmed.startsWith("ws://") || trimmed.startsWith("wss://")) {
            trimmed
        } else {
            "ws://$trimmed"
        }
        return if (withScheme.endsWith(ProtocolEvents.DEFAULT_PATH)) {
            withScheme
        } else {
            withScheme.trimEnd('/') + ProtocolEvents.DEFAULT_PATH
        }
    }
}
