package com.blueair.android

import com.blueair.android.protocol.MediaCodec
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class MediaCodecTest {

    @Test
    fun headerMatchesPythonBigEndianStructBdI() {
        val payload = "jpeg".toByteArray(Charsets.US_ASCII)
        val packet = MediaCodec.encode(
            kind = MediaCodec.MediaKind.SCREEN_FRAME,
            ts = 0.5,
            seq = 17L,
            payload = payload,
        )
        assertEquals(MediaCodec.HEADER_BYTES + payload.size, packet.size)
        // struct.pack(">BdI", 1, 0.5, 17)
        val expectedHeader = byteArrayOf(
            1,
            0x3f, 0xe0.toByte(), 0, 0, 0, 0, 0, 0,
            0, 0, 0, 17,
        )
        assertArrayEquals(expectedHeader, packet.copyOfRange(0, 13))

        val decoded = MediaCodec.decode(packet)
        assertEquals(MediaCodec.MediaKind.SCREEN_FRAME, decoded.kind)
        assertEquals(0.5, decoded.ts, 0.0)
        assertEquals(17L, decoded.seq)
        assertArrayEquals(payload, decoded.payload)
    }

    @Test
    fun audioInAndVoiceOutRoundTripWithUnsigned32BitSeq() {
        val pcm = byteArrayOf(0x01, 0x02, 0xFE.toByte(), 0x7F)
        val highSeq = 0x8000_0005L

        val audioInPacket = MediaCodec.encode(MediaCodec.MediaKind.AUDIO_IN, 12.25, highSeq, pcm)
        val decodedAudio = MediaCodec.decode(audioInPacket)
        assertEquals(MediaCodec.MediaKind.AUDIO_IN, decodedAudio.kind)
        assertEquals(12.25, decodedAudio.ts, 0.0)
        assertEquals(highSeq, decodedAudio.seq)
        assertArrayEquals(pcm, decodedAudio.payload)

        val voiceOutPacket = MediaCodec.encode(MediaCodec.MediaKind.VOICE_OUT, 99.75, 1L, pcm)
        val decodedVoice = MediaCodec.decode(voiceOutPacket)
        assertEquals(MediaCodec.MediaKind.VOICE_OUT, decodedVoice.kind)
        assertEquals(99.75, decodedVoice.ts, 0.0)
        assertEquals(1L, decodedVoice.seq)
        assertArrayEquals(pcm, decodedVoice.payload)
    }

    @Test
    fun decodeRejectsMalformedPackets() {
        assertThrows(IllegalArgumentException::class.java) {
            MediaCodec.decode(byteArrayOf(1, 2, 3, 4))
        }
        val badKind = byteArrayOf(99, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1)
        assertThrows(IllegalArgumentException::class.java) {
            MediaCodec.decode(badKind)
        }
        assertThrows(IllegalArgumentException::class.java) {
            MediaCodec.encode(MediaCodec.MediaKind.AUDIO_IN, Double.NaN, 1L, byteArrayOf(0, 0))
        }
        assertThrows(IllegalArgumentException::class.java) {
            MediaCodec.encode(MediaCodec.MediaKind.AUDIO_IN, -1.0, 1L, byteArrayOf(0, 0))
        }
    }
}
