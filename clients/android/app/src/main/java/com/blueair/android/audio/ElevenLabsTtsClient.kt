package com.blueair.android.audio

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import okhttp3.Call
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.IOException
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference

/**
 * Direct ElevenLabs streaming TTS client (`output_format=pcm_24000`) for standalone/paired Android voice output.
 * Supports instant `cancelActiveStream()` for barge-in without waiting for the HTTP response to finish.
 */
class ElevenLabsTtsClient(
    private val httpClient: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .build(),
    private val baseUrl: String = DEFAULT_BASE_URL,
) {
    companion object {
        const val DEFAULT_BASE_URL = "https://api.elevenlabs.io/v1"
        const val DEFAULT_MODEL_ID = "eleven_flash_v2_5"
        private val JSON_MEDIA = "application/json; charset=utf-8".toMediaType()
    }

    @Serializable
    data class VoiceSettings(
        val stability: Double = 0.45,
        @kotlinx.serialization.SerialName("similarity_boost") val similarityBoost: Double = 0.78,
        val style: Double = 0.15,
    )

    @Serializable
    data class TtsRequest(
        val text: String,
        @kotlinx.serialization.SerialName("model_id") val modelId: String = DEFAULT_MODEL_ID,
        @kotlinx.serialization.SerialName("voice_settings") val voiceSettings: VoiceSettings = VoiceSettings(),
    )

    private val json = Json { encodeDefaults = true }
    private val activeCall = AtomicReference<Call?>(null)

    fun cancelActiveStream() {
        activeCall.getAndSet(null)?.cancel()
    }

    suspend fun streamPcm24k(
        text: String,
        apiKey: String,
        voiceId: String,
        modelId: String = DEFAULT_MODEL_ID,
        onPcmChunk: (ByteArray) -> Unit,
    ): Result<Unit> = withContext(Dispatchers.IO) {
        val cleanText = text.trim()
        if (cleanText.isEmpty()) return@withContext Result.success(Unit)
        if (apiKey.isBlank()) {
            return@withContext Result.failure(IllegalStateException("ElevenLabs API key not configured"))
        }
        val cleanVoiceId = voiceId.trim()
        if (cleanVoiceId.isEmpty()) {
            return@withContext Result.failure(IllegalArgumentException("Voice ID is empty"))
        }

        cancelActiveStream()
        val url = "${baseUrl.trimEnd('/')}/text-to-speech/$cleanVoiceId/stream?output_format=pcm_24000"
        val payload = json.encodeToString(
            TtsRequest(
                text = cleanText,
                modelId = modelId.ifBlank { DEFAULT_MODEL_ID },
            )
        )
        val request = Request.Builder()
            .url(url)
            .addHeader("xi-api-key", apiKey.trim())
            .addHeader("Accept", "application/octet-stream")
            .post(payload.toRequestBody(JSON_MEDIA))
            .build()

        val call = httpClient.newCall(request)
        activeCall.set(call)
        try {
            call.execute().use { response ->
                if (!response.isSuccessful) {
                    return@withContext Result.failure(
                        IOException("ElevenLabs TTS HTTP ${response.code}")
                    )
                }
                val body = response.body ?: return@withContext Result.failure(
                    IOException("Empty ElevenLabs response body")
                )
                body.byteStream().use { stream ->
                    val buffer = ByteArray(4800) // 100ms at 24kHz PCM16 mono
                    var carry = -1
                    while (!call.isCanceled()) {
                        val read = stream.read(buffer)
                        if (read <= 0) break
                        var start = 0
                        if (carry >= 0) {
                            val pair = byteArrayOf(carry.toByte(), buffer[0])
                            onPcmChunk(pair)
                            carry = -1
                            start = 1
                        }
                        val remaining = read - start
                        val evenLen = remaining and 1.inv()
                        if (evenLen > 0) {
                            onPcmChunk(buffer.copyOfRange(start, start + evenLen))
                        }
                        if ((remaining and 1) == 1) {
                            carry = buffer[read - 1].toInt() and 0xFF
                        }
                    }
                }
            }
            Result.success(Unit)
        } catch (t: Throwable) {
            if (call.isCanceled()) {
                Result.success(Unit)
            } else {
                Result.failure(t)
            }
        } finally {
            activeCall.compareAndSet(call, null)
        }
    }
}
