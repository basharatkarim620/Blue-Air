package com.blueair.android

import com.blueair.android.audio.IndianVoicePresets
import com.blueair.android.audio.SpeechLanguage
import com.blueair.android.link.DeviceTarget
import com.blueair.android.link.LinkClient
import com.blueair.android.link.LinkClipboardPayload
import com.blueair.android.link.LinkCommand
import com.blueair.android.link.LinkContextPayload
import com.blueair.android.link.LinkEvents
import com.blueair.android.link.LinkJson
import com.blueair.android.link.LinkPairRequest
import com.blueair.android.link.LinkPairedResponse
import com.blueair.android.link.LinkResult
import com.blueair.android.link.LinkRouter
import com.blueair.android.link.LinkStopPayload
import com.blueair.android.link.PairingInfo
import com.blueair.android.link.PairingUriParser
import com.blueair.android.link.RouteKind
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class LinkProtocolTest {

    @Test
    fun pairingUriAndQrJsonRoundTripAndValidation() {
        val original = PairingInfo(
            host = "192.168.1.42",
            port = 8766,
            pin = "482910",
            deviceId = "win-desktop-01",
            deviceName = "Arjun Desktop",
            relayUrl = "wss://relay.blueair.example/link",
        )
        val uri = original.toUri()
        assertTrue(uri.startsWith("blueair://pair?"))

        val parsed = PairingUriParser.parse(uri).getOrThrow()
        assertEquals(original.host, parsed.host)
        assertEquals(original.port, parsed.port)
        assertEquals(original.pin, parsed.pin)
        assertEquals(original.deviceId, parsed.deviceId)
        assertEquals(original.deviceName, parsed.deviceName)
        assertEquals(original.relayUrl, parsed.relayUrl)
        assertEquals("ws://192.168.1.42:8766/v1/link", parsed.webSocketUrl(preferRelay = false))
        assertEquals("wss://relay.blueair.example/link/v1/link", parsed.webSocketUrl(preferRelay = true))

        val qrJson = """{"v":1,"uri":"${uri.replace("\"", "\\\"")}","host":"192.168.1.42","port":8766,"pin":"482910"}"""
        val parsedQr = PairingUriParser.parse(qrJson).getOrThrow()
        assertEquals("192.168.1.42", parsedQr.host)
        assertEquals("482910", parsedQr.pin)

        assertTrue(PairingUriParser.parse("https://example.com").isFailure)
        assertTrue(PairingUriParser.parse("blueair://pair?host=10.0.0.5&pin=12ab").isFailure)
        assertTrue(PairingUriParser.parse("blueair://pair?pin=123456").isFailure)
    }

    @Test
    fun crossDeviceHinglishHindiEnglishRouting() {
        val pcCmd = LinkRouter.routeCommand("PC pe Chrome kholo", localPlatform = "android")
        assertEquals(DeviceTarget.PC, pcCmd.target)
        assertEquals(RouteKind.COMMAND, pcCmd.kind)
        assertEquals("open \"Chrome\"", pcCmd.normalizedAction)

        val pcHindi = LinkRouter.routeCommand("पीसी पर नोटपैड खोलो", localPlatform = "android")
        assertEquals(DeviceTarget.PC, pcHindi.target)
        assertEquals("open \"नोटपैड\"", pcHindi.normalizedAction)

        val phoneCmd = LinkRouter.routeCommand("Phone pe WhatsApp kholo", localPlatform = "pc")
        assertEquals(DeviceTarget.ANDROID, phoneCmd.target)
        assertEquals(RouteKind.COMMAND, phoneCmd.kind)
        assertEquals("open \"WhatsApp\"", phoneCmd.normalizedAction)

        val phoneEn = LinkRouter.routeCommand("on my phone open Settings", localPlatform = "pc")
        assertEquals(DeviceTarget.ANDROID, phoneEn.target)
        assertEquals("open \"Settings\"", phoneEn.normalizedAction)

        val clipToPc = LinkRouter.routeCommand("PC pe clipboard bhejo", localPlatform = "android")
        assertEquals(DeviceTarget.PC, clipToPc.target)
        assertEquals(RouteKind.CLIPBOARD, clipToPc.kind)

        val localAndroid = LinkRouter.routeCommand("Settings kholo", localPlatform = "android")
        assertEquals(DeviceTarget.LOCAL, localAndroid.target)
        assertEquals("open \"Settings\"", localAndroid.normalizedAction)
    }

    @Test
    fun linkMessagesSerializeFlatAndDispatchBothFormats() {
        val pairJson = LinkJson.encode(
            LinkEvents.LINK_PAIR,
            LinkPairRequest(deviceId = "android-1", deviceName = "Pixel", pin = "123456"),
        )
        assertTrue(pairJson.contains("\"type\":\"link.pair\""))
        assertTrue(pairJson.contains("\"pin\":\"123456\""))
        assertFalse(pairJson.contains("\"data\":"))

        val stopJson = LinkJson.encode(
            LinkEvents.LINK_STOP,
            LinkStopPayload(reason = "android_stop_button", sourceDevice = "android-1"),
        )
        assertTrue(stopJson.contains("\"type\":\"link.stop\""))

        var pairedResp: LinkPairedResponse? = null
        var receivedCmd: LinkCommand? = null
        var receivedClip: LinkClipboardPayload? = null
        var receivedCtx: LinkContextPayload? = null
        var receivedStop: LinkStopPayload? = null
        var receivedResult: LinkResult? = null

        val client = LinkClient(
            deviceId = "android-1",
            deviceName = "Pixel",
            listener = object : LinkClient.Listener {
                override fun onPaired(response: LinkPairedResponse) { pairedResp = response }
                override fun onCommand(command: LinkCommand) { receivedCmd = command }
                override fun onClipboard(clipboard: LinkClipboardPayload) { receivedClip = clipboard }
                override fun onContext(context: LinkContextPayload) { receivedCtx = context }
                override fun onStop(stop: LinkStopPayload) { receivedStop = stop }
                override fun onResult(result: LinkResult) { receivedResult = result }
            },
        )

        // Flat Python LinkServer frames
        client.handleIncoming("""{"type":"link.paired","ok":true,"session_token":"tok_abc","device_id":"pc-1","device_name":"Office PC"}""")
        client.handleIncoming("""{"type":"link.command","command_id":"c1","text":"Phone pe WhatsApp kholo","source_device":"pc-1","target_device":"android"}""")
        client.handleIncoming("""{"type":"link.clipboard","text":"https://blueair.dev","device_id":"pc-1","ts":5.0}""")
        client.handleIncoming("""{"type":"link.context","messages":[{"role":"assistant","text":"Done!","ts":5.1,"source_device":"pc-1"}]}""")
        client.handleIncoming("""{"type":"link.result","command_id":"c2","ok":true,"message":"Chrome opened","device_id":"pc-1"}""")
        client.handleIncoming("""{"type":"link.stop","reason":"double_esc","device_id":"pc-1"}""")
        client.handleIncoming("""{"type":"link.pong","ts":5.2}""")

        assertTrue(client.isPaired)
        assertEquals("tok_abc", pairedResp?.sessionToken)
        assertEquals("c1", receivedCmd?.commandId)
        assertEquals("Phone pe WhatsApp kholo", receivedCmd?.text)
        assertEquals("https://blueair.dev", receivedClip?.text)
        assertEquals("pc-1", receivedClip?.sourceDevice)
        assertEquals("Done!", receivedCtx?.messages?.firstOrNull()?.text)
        assertEquals("c2", receivedResult?.commandId)
        assertEquals(true, receivedResult?.ok)
        assertEquals("double_esc", receivedStop?.reason)
        assertEquals("pc-1", receivedStop?.sourceDevice)

        // Also verifies backward compatibility with `cmd_id` & nested `data`
        client.handleIncoming("""{"type":"link.command","data":{"cmd_id":"c3","text":"Settings kholo"}}""")
        assertEquals("c3", receivedCmd?.commandId)
        client.shutdown()
    }

    @Test
    fun speechLanguageAndIndianVoicePresetsMatchBrain() {
        assertEquals(SpeechLanguage.HINGLISH, SpeechLanguage.fromCode("hi-latn"))
        assertEquals(SpeechLanguage.HINDI, SpeechLanguage.fromCode("hi_IN"))
        assertEquals(SpeechLanguage.AUTO, SpeechLanguage.fromCode("auto"))

        assertEquals("ecp3DWciuUyW7BYM7II1", IndianVoicePresets.resolveVoiceId("anika", SpeechLanguage.HINGLISH))
        assertEquals("zT03pEAEi0VHKObhgDXy", IndianVoicePresets.resolveVoiceId("arjun", SpeechLanguage.ENGLISH))
        assertEquals("1qEiC6qsybMkmnNdVMbK", IndianVoicePresets.resolveVoiceId("neha", SpeechLanguage.HINDI))
        assertEquals("m5qndnI7u4OAdXhH0Mr5", IndianVoicePresets.resolveVoiceId("kabir", SpeechLanguage.ENGLISH))
        assertEquals("custom_voice_123", IndianVoicePresets.resolveVoiceId("custom_voice_123", SpeechLanguage.ENGLISH))
    }
}
