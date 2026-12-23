package com.blueair.android.protocol

import java.nio.ByteBuffer
import java.nio.ByteOrder

/**
 * Binary media frame codec matching `x-media` in `protocol/freefall-protocol.v1.json`:
 * exact 13-byte big-endian header `>BdI` (`kind:uint8`, `ts:float64`, `seq:uint32`)
 * followed by payload bytes (JPEG for screen_frame, PCM16 24 kHz mono LE for audio).
 */
object MediaCodec {
    const val HEADER_STRUCT = ">BdI"
    const val HEADER_BYTES = 13
    const val AUDIO_SAMPLE_RATE_HZ = 24000
    const val AUDIO_CHANNELS = 1
    const val AUDIO_BITS_PER_SAMPLE = 16

    enum class MediaKind(val code: Byte, val wireName: String) {
        SCREEN_FRAME(1, "screen_frame"),
        AUDIO_IN(2, "audio_in"),
        VOICE_OUT(3, "voice_out");

        companion object {
            fun fromByte(value: Byte): MediaKind {
                return entries.firstOrNull { it.code == value }
                    ?: throw IllegalArgumentException("Unknown media kind: ${value.toInt() and 0xFF}")
            }
        }
    }

    data class DecodedMediaFrame(
        val kind: MediaKind,
        val ts: Double,
        val seq: Long,
        val payload: ByteArray,
    ) {
        override fun equals(other: Any?): Boolean {
            if (this === other) return true
            if (other !is DecodedMediaFrame) return false
            return kind == other.kind &&
                ts == other.ts &&
                seq == other.seq &&
                payload.contentEquals(other.payload)
        }

        override fun hashCode(): Int {
            var result = kind.hashCode()
            result = 31 * result + ts.hashCode()
            result = 31 * result + seq.hashCode()
            result = 31 * result + payload.contentHashCode()
            return result
        }
    }

    fun encode(kind: MediaKind, ts: Double, seq: Long, payload: ByteArray): ByteArray {
        require(ts.isFinite() && ts >= 0.0) { "Invalid media timestamp: $ts" }
        require(seq in 0L..0xFFFFFFFFL) { "Media sequence out of uint32 range: $seq" }
        val buffer = ByteBuffer.allocate(HEADER_BYTES + payload.size)
            .order(ByteOrder.BIG_ENDIAN)
        buffer.put(kind.code)
        buffer.putDouble(ts)
        buffer.putInt((seq and 0xFFFFFFFFL).toInt())
        buffer.put(payload)
        return buffer.array()
    }

    fun decode(frame: ByteArray): DecodedMediaFrame {
        require(frame.size >= HEADER_BYTES) {
            "Short media frame: expected at least $HEADER_BYTES bytes, got ${frame.size}"
        }
        val buffer = ByteBuffer.wrap(frame).order(ByteOrder.BIG_ENDIAN)
        val kind = MediaKind.fromByte(buffer.get())
        val ts = buffer.getDouble()
        val seq = buffer.getInt().toLong() and 0xFFFFFFFFL
        require(ts.isFinite() && ts >= 0.0) { "Invalid media timestamp: $ts" }
        val payload = frame.copyOfRange(HEADER_BYTES, frame.size)
        return DecodedMediaFrame(kind = kind, ts = ts, seq = seq, payload = payload)
    }
}
