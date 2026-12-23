package com.blueair.android

import com.blueair.android.protocol.AXElement
import com.blueair.android.protocol.AXElements
import com.blueair.android.protocol.AXQuery
import com.blueair.android.protocol.AXResult
import com.blueair.android.protocol.AxFocusInfo
import com.blueair.android.protocol.BrainWebSocketClient
import com.blueair.android.protocol.ClientState
import com.blueair.android.protocol.CommandResult
import com.blueair.android.protocol.CommandResults
import com.blueair.android.protocol.Commands
import com.blueair.android.protocol.ConfirmReply
import com.blueair.android.protocol.ConfirmRequest
import com.blueair.android.protocol.DisplayInfo
import com.blueair.android.protocol.Envelope
import com.blueair.android.protocol.ErrorPayload
import com.blueair.android.protocol.FrameMeta
import com.blueair.android.protocol.InputNack
import com.blueair.android.protocol.InputTextAppend
import com.blueair.android.protocol.LabelUpdated
import com.blueair.android.protocol.PointerPoint
import com.blueair.android.protocol.ProtocolCapabilities
import com.blueair.android.protocol.ProtocolEvents
import com.blueair.android.protocol.ProtocolJson
import com.blueair.android.protocol.ProtocolModes
import com.blueair.android.protocol.Say
import com.blueair.android.protocol.SessionCreate
import com.blueair.android.protocol.SessionCreated
import com.blueair.android.protocol.TaskUpdated
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ProtocolSerializationTest {

    @Test
    fun protocolEventSetsMatchSpecCounts() {
        assertEquals(19, ProtocolEvents.CLIENT_TO_BRAIN_EVENTS.size)
        assertEquals(15, ProtocolEvents.BRAIN_TO_CLIENT_EVENTS.size)
        assertEquals(setOf("dry-run", "background", "drive", "guide"), ProtocolModes.ALL)
        assertEquals(listOf("ax.query", "ax.elements", "voice.out"), ProtocolCapabilities.ANDROID_DEFAULT)
    }

    @Test
    fun sessionCreateMatchesFreefallProtocolSchema() {
        val sc = SessionCreate(
            client = ProtocolEvents.CLIENT_NAME,
            displays = listOf(DisplayInfo(id = 1L, widthPt = 412.0, heightPt = 915.0, scale = 2.625)),
            modes = listOf("dry-run", "guide", "drive"),
            mode = "dry-run",
            inputBackend = "accessibility",
            capabilities = listOf("ax.query", "ax.elements", "voice.out"),
            driveConsent = false,
            confirmations = true,
        )
        val encoded = ProtocolJson.encodeEnvelope(
            type = ProtocolEvents.SESSION_CREATE,
            data = sc,
            id = "evt_1",
            ts = 0.0,
        )
        val obj = ProtocolJson.json.parseToJsonElement(encoded).jsonObject
        assertEquals("session.create", obj["type"]?.jsonPrimitive?.content)
        val data = obj["data"]!!.jsonObject
        assertEquals("blueair-android/0.3", data["client"]?.jsonPrimitive?.content)
        assertEquals("accessibility", data["input_backend"]?.jsonPrimitive?.content)
        assertEquals("dry-run", data["mode"]?.jsonPrimitive?.content)
        assertEquals("false", data["drive_consent"]?.jsonPrimitive?.content)
        assertEquals("true", data["confirmations"]?.jsonPrimitive?.content)
        assertEquals(3, data["capabilities"]?.jsonArray?.size)
        assertEquals(1, data["displays"]?.jsonArray?.size)
    }

    @Test
    fun clientEventsEncodeRequiredFieldsCleanly() {
        val emptyAudioEnd = ProtocolJson.encodeEmptyEnvelope(ProtocolEvents.INPUT_AUDIO_END, id = "evt_2", ts = 1.2)
        val audioObj = ProtocolJson.json.parseToJsonElement(emptyAudioEnd).jsonObject
        assertEquals("input.audio.end", audioObj["type"]?.jsonPrimitive?.content)
        assertTrue(audioObj["data"]!!.jsonObject.isEmpty())

        val nackJson = ProtocolJson.encodeEnvelope(
            ProtocolEvents.COMPUTER_INPUT_NACK,
            InputNack(scope = "escape", cmdIds = listOf("c_0001"), released = emptyList()),
        )
        val nackEnv = ProtocolJson.json.decodeFromString<Envelope>(nackJson)
        val nack = ProtocolJson.decodeData<InputNack>(nackEnv)
        assertEquals("escape", nack.scope)
        assertEquals(listOf("c_0001"), nack.cmdIds)

        val replyJson = ProtocolJson.encodeEnvelope(
            ProtocolEvents.CONFIRM_REPLY,
            ConfirmReply(confirmId = "cfm_1", approved = false),
        )
        val reply = ProtocolJson.decodeData<ConfirmReply>(ProtocolJson.json.decodeFromString(replyJson))
        assertEquals("cfm_1", reply.confirmId)
        assertFalse(reply.approved)

        val cmdResJson = ProtocolJson.encodeEnvelope(
            ProtocolEvents.COMPUTER_COMMAND_RESULTS,
            CommandResults(
                results = listOf(
                    CommandResult(
                        cmdId = "c_1",
                        ok = true,
                        at = 2.5,
                        observed = buildJsonObject { put("via", JsonPrimitive("dry-run")) },
                    )
                )
            ),
        )
        val res = ProtocolJson.decodeData<CommandResults>(ProtocolJson.json.decodeFromString(cmdResJson))
        assertEquals(1, res.results.size)
        assertTrue(res.results[0].ok)

        val textJson = ProtocolJson.encodeEnvelope(
            ProtocolEvents.INPUT_TEXT_APPEND,
            InputTextAppend(text = "WhatsApp kholo", spoken = true),
        )
        val textDecoded = ProtocolJson.decodeData<InputTextAppend>(ProtocolJson.json.decodeFromString(textJson))
        assertEquals("WhatsApp kholo", textDecoded.text)
        assertEquals(true, textDecoded.spoken)

        val stateJson = ProtocolJson.encodeEnvelope(
            ProtocolEvents.CLIENT_STATE,
            ClientState(
                held = emptyList(),
                frontmostApp = "Settings",
                pointer = PointerPoint(0.0, 0.0),
                driveConsent = false,
                axFocus = AxFocusInfo(role = "button", title = "Wi-Fi"),
            ),
        )
        val stateDecoded = ProtocolJson.decodeData<ClientState>(ProtocolJson.json.decodeFromString(stateJson))
        assertEquals("Settings", stateDecoded.frontmostApp)
        assertEquals("Wi-Fi", stateDecoded.axFocus?.title)

        val metaJson = ProtocolJson.encodeEnvelope(
            ProtocolEvents.MEDIA_FRAME_META,
            FrameMeta(seq = 42L, width = 720, height = 1280, display = 1L, scale = 2.0, captured = 3.1),
        )
        val metaDecoded = ProtocolJson.decodeData<FrameMeta>(ProtocolJson.json.decodeFromString(metaJson))
        assertEquals(42L, metaDecoded.seq)

        val axResJson = ProtocolJson.encodeEnvelope(
            ProtocolEvents.AX_RESULT,
            AXResult(
                queryId = "q_1",
                app = "Chrome",
                elements = listOf(AXElement(n = 1, role = "button", title = "Search", x = 10, y = 20, w = 80, h = 40)),
                frame = listOf(720, 1280),
            ),
        )
        val axResDecoded = ProtocolJson.decodeData<AXResult>(ProtocolJson.json.decodeFromString(axResJson))
        assertEquals("q_1", axResDecoded.queryId)

        val axElJson = ProtocolJson.encodeEnvelope(
            ProtocolEvents.AX_ELEMENTS,
            AXElements(
                table = "t_42",
                frameSeq = 42L,
                frame = listOf(720, 1280),
                elements = listOf(AXElement(n = 1, role = "textfield", placeholder = "URL", x = 10, y = 50, w = 600, h = 44)),
            ),
        )
        val axElDecoded = ProtocolJson.decodeData<AXElements>(ProtocolJson.json.decodeFromString(axElJson))
        assertEquals("t_42", axElDecoded.table)
    }

    @Test
    fun brainEventsDispatchThroughWebSocketClient() {
        var connected: SessionCreated? = null
        var label: LabelUpdated? = null
        var commands: Commands? = null
        var confirm: ConfirmRequest? = null
        var query: AXQuery? = null
        var say: Say? = null
        var task: TaskUpdated? = null
        var err: ErrorPayload? = null

        val client = BrainWebSocketClient(
            listener = object : BrainWebSocketClient.Listener {
                override fun onConnected(sessionCreated: SessionCreated) { connected = sessionCreated }
                override fun onLabelUpdated(labelUpdated: LabelUpdated) { label = labelUpdated }
                override fun onCommands(c: Commands) { commands = c }
                override fun onConfirmRequest(request: ConfirmRequest) { confirm = request }
                override fun onAxQuery(q: AXQuery) { query = q }
                override fun onSay(s: Say) { say = s }
                override fun onTaskUpdated(t: TaskUpdated) { task = t }
                override fun onError(e: ErrorPayload) { err = e }
            }
        )

        client.handleTextMessage("""{"type":"session.created","id":"e1","session":"s_1","ts":0.1,"data":{"session":"s_1","brain":"blueair/0.3","provider":"fake:demo"}}""")
        client.handleTextMessage("""{"type":"computer.label.updated","id":"e2","session":"s_1","ts":0.2,"data":{"label":"Working"}}""")
        client.handleTextMessage("""{"type":"computer.commands","id":"e3","session":"s_1","ts":0.3,"data":{"cmds":[{"cmd_id":"c_1","line":"click 100 200","mode":"dry-run"}]}}""")
        client.handleTextMessage("""{"type":"confirm.request","id":"e4","session":"s_1","ts":0.4,"data":{"confirm_id":"cfm_1","cmd_id":"c_2","summary":"send message","countdown_s":60}}""")
        client.handleTextMessage("""{"type":"ax.query","id":"e5","session":"s_1","ts":0.5,"data":{"query_id":"q_99"}}""")
        client.handleTextMessage("""{"type":"say","id":"e6","session":"s_1","ts":0.6,"data":{"text":"Namaste!"}}""")
        client.handleTextMessage("""{"type":"task.updated","id":"e7","session":"s_1","ts":0.7,"data":{"task_id":1,"state":"done","title":"Open Chrome","origin":"user"}}""")
        client.handleTextMessage("""{"type":"error","id":"e8","session":"s_1","ts":0.8,"data":{"code":"audio","message":"No speech heard"}}""")

        assertEquals("s_1", connected?.session)
        assertEquals("blueair/0.3", connected?.brain)
        assertEquals("Working", label?.label)
        assertEquals("click 100 200", commands?.cmds?.firstOrNull()?.line)
        assertEquals("cfm_1", confirm?.confirmId)
        assertEquals("q_99", query?.queryId)
        assertEquals("Namaste!", say?.text)
        assertEquals("done", task?.state)
        assertNotNull(err)
        assertEquals("audio", err?.code)
    }
}
