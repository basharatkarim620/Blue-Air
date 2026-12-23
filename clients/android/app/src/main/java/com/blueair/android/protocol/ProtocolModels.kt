package com.blueair.android.protocol

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.decodeFromJsonElement
import kotlinx.serialization.json.encodeToJsonElement
import kotlinx.serialization.json.jsonObject

/**
 * Blue Air client-brain protocol v1 wire models matching `protocol/freefall-protocol.v1.json`.
 */
object ProtocolEvents {
    const val PROTOCOL_VERSION = 1
    const val DEFAULT_PATH = "/v1/session"
    const val DEFAULT_URL = "ws://127.0.0.1:8765/v1/session"
    const val CLIENT_NAME = "blueair-android/0.3"
    const val INPUT_BACKEND = "accessibility"

    // Client-to-brain events (19)
    const val SESSION_CREATE = "session.create"
    const val INPUT_TEXT_APPEND = "input.text.append"
    const val INPUT_AUDIO_END = "input.audio.end"
    const val COMPUTER_COMMAND_RESULTS = "computer.command.results"
    const val COMPUTER_INPUT_NACK = "computer.input.nack"
    const val TASK_ACTIVATE = "task.activate"
    const val TASK_DISMISS = "task.dismiss"
    const val TASK_FINISH = "task.finish"
    const val CONFIRM_REPLY = "confirm.reply"
    const val CLIENT_STATE = "client.state"
    const val MEDIA_FRAME_META = "media.frame.meta"
    const val LIVE_START = "live.start"
    const val LIVE_STOP = "live.stop"
    const val AX_RESULT = "ax.result"
    const val AX_ELEMENTS = "ax.elements"
    const val MEMORY_SET = "memory.set"
    const val ANSWER_INSERT = "answer.insert"
    const val DRAW_EVENT = "draw.event"
    const val ROUTINES_SET = "routines.set"

    val CLIENT_TO_BRAIN_EVENTS: Set<String> = setOf(
        SESSION_CREATE,
        INPUT_TEXT_APPEND,
        INPUT_AUDIO_END,
        COMPUTER_COMMAND_RESULTS,
        COMPUTER_INPUT_NACK,
        TASK_ACTIVATE,
        TASK_DISMISS,
        TASK_FINISH,
        CONFIRM_REPLY,
        CLIENT_STATE,
        MEDIA_FRAME_META,
        LIVE_START,
        LIVE_STOP,
        AX_RESULT,
        AX_ELEMENTS,
        MEMORY_SET,
        ANSWER_INSERT,
        DRAW_EVENT,
        ROUTINES_SET,
    )

    // Brain-to-client events (15)
    const val SESSION_CREATED = "session.created"
    const val COMPUTER_LABEL_UPDATED = "computer.label.updated"
    const val COMPUTER_COMMANDS = "computer.commands"
    const val COMPUTER_SAFETY_STARTED = "computer.safety.started"
    const val COMPUTER_SAFETY_FINISHED = "computer.safety.finished"
    const val CONFIRM_REQUEST = "confirm.request"
    const val INK_DRAW = "ink.draw"
    const val SAY = "say"
    const val TASK_UPDATED = "task.updated"
    const val CLOCK_REPORT = "clock.report"
    const val ERROR = "error"
    const val LIVE_STATE = "live.state"
    const val LIVE_TRANSCRIPT = "live.transcript"
    const val LIVE_ACTIVITY = "live.activity"
    const val AX_QUERY = "ax.query"

    val BRAIN_TO_CLIENT_EVENTS: Set<String> = setOf(
        SESSION_CREATED,
        COMPUTER_LABEL_UPDATED,
        COMPUTER_COMMANDS,
        COMPUTER_SAFETY_STARTED,
        COMPUTER_SAFETY_FINISHED,
        CONFIRM_REQUEST,
        INK_DRAW,
        SAY,
        TASK_UPDATED,
        CLOCK_REPORT,
        ERROR,
        LIVE_STATE,
        LIVE_TRANSCRIPT,
        LIVE_ACTIVITY,
        AX_QUERY,
    )
}

object ProtocolModes {
    const val DRY_RUN = "dry-run"
    const val BACKGROUND = "background"
    const val DRIVE = "drive"
    const val GUIDE = "guide"

    val ALL: Set<String> = setOf(DRY_RUN, BACKGROUND, DRIVE, GUIDE)
    val ANDROID_MODES: List<String> = listOf(DRY_RUN, GUIDE, DRIVE)
}

object ProtocolCapabilities {
    const val AX_QUERY = "ax.query"
    const val AX_ELEMENTS = "ax.elements"
    const val LIVE = "live"
    const val VOICE_OUT = "voice.out"
    const val DRAW = "draw"
    const val DRAW_VISIBLE = "draw.visible"
    const val ROUTINES = "routines"

    val ANDROID_DEFAULT: List<String> = listOf(AX_QUERY, AX_ELEMENTS, VOICE_OUT)
}

object ProtocolJson {
    val json: Json = Json {
        encodeDefaults = true
        explicitNulls = false
        ignoreUnknownKeys = true
    }

    inline fun <reified T> encodeEnvelope(
        type: String,
        data: T,
        id: String? = null,
        session: String? = null,
        ts: Double? = null,
    ): String {
        val dataObj = json.encodeToJsonElement(data).jsonObject
        return json.encodeToString(
            Envelope(
                type = type,
                id = id,
                session = session,
                ts = ts,
                data = dataObj,
            )
        )
    }

    fun encodeEmptyEnvelope(
        type: String,
        id: String? = null,
        session: String? = null,
        ts: Double? = null,
    ): String = json.encodeToString(
        Envelope(
            type = type,
            id = id,
            session = session,
            ts = ts,
            data = buildJsonObject {},
        )
    )

    inline fun <reified T> decodeData(envelope: Envelope): T {
        return json.decodeFromJsonElement(envelope.data)
    }
}

@Serializable
data class Envelope(
    val type: String,
    val id: String? = null,
    val session: String? = null,
    val ts: Double? = null,
    val data: JsonObject = buildJsonObject {},
)

@Serializable
data class DisplayInfo(
    val id: Long,
    @SerialName("width_pt") val widthPt: Double,
    @SerialName("height_pt") val heightPt: Double,
    val scale: Double,
    val origin: List<Double> = listOf(0.0, 0.0),
)

@Serializable
data class SessionCreate(
    val client: String = ProtocolEvents.CLIENT_NAME,
    val displays: List<DisplayInfo> = emptyList(),
    val modes: List<String> = ProtocolModes.ANDROID_MODES,
    val mode: String = ProtocolModes.DRY_RUN,
    @SerialName("input_backend") val inputBackend: String = ProtocolEvents.INPUT_BACKEND,
    @SerialName("target_app") val targetApp: String? = null,
    val capabilities: List<String> = ProtocolCapabilities.ANDROID_DEFAULT,
    @SerialName("drive_consent") val driveConsent: Boolean = false,
    val capture: String? = null,
    val confirmations: Boolean = true,
    val platform: String? = null,
    @SerialName("app_notes") val appNotes: Boolean? = null,
    @SerialName("owner_nonce") val ownerNonce: String? = null,
    @SerialName("owner_proof") val ownerProof: String? = null,
)

@Serializable
data class SessionCreated(
    val session: String,
    val brain: String,
    val provider: String? = null,
    val decider: String? = null,
    val stt: String? = null,
    val routines: Boolean? = null,
    @SerialName("voice_local") val voiceLocal: Boolean? = null,
    @SerialName("owner_proof") val ownerProof: String? = null,
)

@Serializable
data class InputTextAppend(
    val text: String,
    @SerialName("routine_only") val routineOnly: Boolean? = null,
    val replay: Boolean? = null,
    val spoken: Boolean? = null,
)

@Serializable
data class CommandResults(
    val results: List<CommandResult>,
)

@Serializable
data class CommandResult(
    @SerialName("cmd_id") val cmdId: String,
    val ok: Boolean,
    val at: Double,
    val error: String? = null,
    val observed: JsonObject? = null,
)

@Serializable
data class InputNack(
    val scope: String,
    @SerialName("cmd_ids") val cmdIds: List<String> = emptyList(),
    val released: List<String> = emptyList(),
)

@Serializable
data class TaskAction(
    @SerialName("task_id") val taskId: JsonElement,
)

@Serializable
data class ConfirmReply(
    @SerialName("confirm_id") val confirmId: String,
    val approved: Boolean,
)

@Serializable
data class PointerPoint(
    val x: Double,
    val y: Double,
)

@Serializable
data class AxFocusInfo(
    val role: String,
    val title: String,
    val context: String? = null,
    @SerialName("after_cmd") val afterCmd: String? = null,
)

@Serializable
data class ClientState(
    val held: List<String> = emptyList(),
    @SerialName("frontmost_app") val frontmostApp: String? = null,
    @SerialName("frontmost_bundle") val frontmostBundle: String? = null,
    val pointer: PointerPoint = PointerPoint(0.0, 0.0),
    @SerialName("drive_consent") val driveConsent: Boolean? = null,
    @SerialName("ax_focus") val axFocus: AxFocusInfo? = null,
    @SerialName("frames_held") val framesHeld: String? = null,
    @SerialName("frames_held_since") val framesHeldSince: Double? = null,
)

@Serializable
data class FrameMeta(
    val seq: Long,
    val width: Int? = null,
    val height: Int? = null,
    val display: Long? = null,
    val scale: Double? = null,
    @SerialName("changed_rect") val changedRect: List<Int>? = null,
    val region: List<Double>? = null,
    val windows: Int? = null,
    val captured: Double? = null,
)

@Serializable
data class LiveStart(
    val provider: String? = null,
    val speak: Boolean? = null,
)

@Serializable
data class AXElement(
    val n: Int? = null,
    val role: String,
    val title: String? = null,
    val label: String? = null,
    val placeholder: String? = null,
    val id: String? = null,
    val value: String? = null,
    val enabled: Boolean? = null,
    val help: String? = null,
    val ancestor: String? = null,
    val dialog: String? = null,
    val layer: String? = null,
    val x: Int,
    val y: Int,
    val w: Int,
    val h: Int,
)

@Serializable
data class AXResult(
    @SerialName("query_id") val queryId: String,
    val app: String? = null,
    val elements: List<AXElement>,
    val windows: List<List<Int>>? = null,
    val frame: List<Int>? = null,
)

@Serializable
data class AXElements(
    val table: String,
    @SerialName("frame_seq") val frameSeq: Long,
    val frame: List<Int>,
    val elements: List<AXElement> = emptyList(),
    val truncated: Boolean? = null,
    val unchanged: Boolean? = null,
)

@Serializable
data class MemorySet(
    val text: String,
)

@Serializable
data class AnswerInsert(
    val text: String,
)

@Serializable
data class DrawEvent(
    val kind: String,
    val ids: List<String>? = null,
    val by: String? = null,
)

@Serializable
data class LabelUpdated(
    val label: String,
    val detail: String? = null,
)

@Serializable
data class TargetPoint(
    val x: Double,
    val y: Double,
    val display: Long? = null,
)

@Serializable
data class ElementRef(
    val table: String,
    val n: Int,
)

@Serializable
data class CommandImage(
    val png: String,
    val width: Int? = null,
    val height: Int? = null,
)

@Serializable
data class WireCommand(
    @SerialName("cmd_id") val cmdId: String,
    val line: String,
    val seq: Long? = null,
    @SerialName("frame_seq") val frameSeq: Long? = null,
    val mode: String? = null,
    val target: TargetPoint? = null,
    val element: ElementRef? = null,
    @SerialName("ax_only") val axOnly: Boolean? = null,
    val confirmed: Boolean? = null,
    val image: CommandImage? = null,
)

@Serializable
data class Commands(
    val cmds: List<WireCommand>,
    val turn: String? = null,
    @SerialName("frame_seq") val frameSeq: Long? = null,
)

@Serializable
data class SafetyEvent(
    @SerialName("cmd_id") val cmdId: String,
    val risk: Double? = null,
    val outcome: String? = null,
    val reason: String? = null,
    val target: TargetPoint? = null,
    @SerialName("frame_seq") val frameSeq: Long? = null,
    val withdrawn: Boolean? = null,
)

@Serializable
data class ConfirmRequest(
    @SerialName("confirm_id") val confirmId: String,
    @SerialName("cmd_id") val cmdId: String? = null,
    val summary: String,
    @SerialName("countdown_s") val countdownS: Double,
)

@Serializable
data class InkDraw(
    val shape: String,
    val params: JsonObject = buildJsonObject {},
    val color: String? = null,
    @SerialName("ttl_ms") val ttlMs: Int? = null,
)

@Serializable
data class Say(
    val text: String,
)

@Serializable
data class TaskUpdated(
    @SerialName("task_id") val taskId: JsonElement,
    val state: String,
    val title: String,
    val notes: JsonElement? = null,
    val routine: JsonObject? = null,
    val origin: String? = null,
)

@Serializable
data class ClockReport(
    @SerialName("cmd_id") val cmdId: String,
    val obs: Double? = null,
    val net: Double? = null,
    val inf: Double? = null,
    val line: Double? = null,
    val disp: Double? = null,
    val app: Double? = null,
    val fb: Double? = null,
)

@Serializable
data class ErrorPayload(
    val code: String,
    val message: String,
    @SerialName("speech_fallback") val speechFallback: Boolean? = null,
)

@Serializable
data class LiveState(
    val on: Boolean,
    val provider: String? = null,
    val fps: Double? = null,
    @SerialName("audio_rate") val audioRate: Int? = null,
    val error: String? = null,
)

@Serializable
data class LiveTranscript(
    val role: String,
    val text: String,
    val final: Boolean? = null,
)

@Serializable
data class LiveActivity(
    val who: String,
    val active: Boolean,
    val interrupted: Boolean? = null,
)

@Serializable
data class AXQuery(
    @SerialName("query_id") val queryId: String,
    val app: String? = null,
)
