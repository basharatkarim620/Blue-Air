package com.blueair.android.audio

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.content.Context
import android.speech.tts.TextToSpeech
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

/**
 * Low-latency streaming PCM16 24kHz mono AudioTrack player supporting both:
 * 1) Non-blocking Brain binary `voice_out` (kind=3) frame queuing via a bounded `Channel` drained on `Dispatchers.IO`, and
 * 2) Direct ElevenLabs streaming TTS fallback (`POST /v1/text-to-speech/{voiceId}/stream?output_format=pcm_24000`).
 *
 * `bargeIn()` / `stop()` immediately cancels active HTTP streaming, drains queued chunks, and pauses/flushes/stops `AudioTrack`.
 */
class VoicePlaybackManager(
    context: Context,
    private val scope: CoroutineScope,
    private val ttsClient: ElevenLabsTtsClient = ElevenLabsTtsClient(),
    private val onSpeakingChanged: (Boolean) -> Unit = {},
) {
    companion object {
        const val SAMPLE_RATE_HZ = 24000
        private const val QUEUE_CAPACITY = 256
    }

    private data class QueuedPcm(
        val generation: Int,
        val pcm16Le: ByteArray,
    )

    private val trackLock = Any()
    @Volatile
    private var audioTrack: AudioTrack? = null
    private val generation = AtomicInteger(0)
    private val speaking = AtomicBoolean(false)
    private var ttsJob: Job? = null
    private var drainJob: Job? = null
    private val localTts = TextToSpeech(context.applicationContext) { }

    private val pcmQueue = Channel<QueuedPcm>(
        capacity = QUEUE_CAPACITY,
        onBufferOverflow = BufferOverflow.DROP_OLDEST,
    )

    init {
        startDrainLoop()
    }

    fun isSpeaking(): Boolean = speaking.get()

    /**
     * Non-blocking enqueue safe to call directly from OkHttp's WebSocket reader thread.
     */
    fun enqueueVoiceOutChunk(pcm16Le: ByteArray) {
        if (pcm16Le.isEmpty()) return
        val evenLen = pcm16Le.size and 1.inv()
        if (evenLen <= 0) return
        val chunk = if (evenLen == pcm16Le.size) pcm16Le else pcm16Le.copyOfRange(0, evenLen)
        val gen = generation.get()
        setSpeaking(true)
        pcmQueue.trySend(QueuedPcm(gen, chunk))
    }

    fun speakWithElevenLabs(
        text: String,
        apiKey: String,
        voiceId: String,
        onError: (String) -> Unit = {},
    ) {
        bargeIn()
        if (apiKey.isBlank()) {
            setSpeaking(true)
            localTts.speak(text, TextToSpeech.QUEUE_FLUSH, null, "blueair-local-${System.nanoTime()}")
            return
        }
        val myGen = generation.get()
        ttsJob = scope.launch(Dispatchers.IO) {
            setSpeaking(true)
            val result = ttsClient.streamPcm24k(
                text = text,
                apiKey = apiKey,
                voiceId = voiceId,
                onPcmChunk = { chunk ->
                    if (myGen == generation.get()) {
                        enqueueVoiceOutChunk(chunk)
                    }
                },
            )
            result.onFailure { err ->
                if (myGen == generation.get()) {
                    onError(err.message ?: "ElevenLabs TTS failed")
                    localTts.speak(text, TextToSpeech.QUEUE_FLUSH, null, "blueair-local-${System.nanoTime()}")
                }
            }
            if (myGen == generation.get() && pcmQueue.isEmpty) {
                setSpeaking(false)
            }
        }
    }

    /**
     * Immediate barge-in / emergency stop: increments generation, cancels active TTS HTTP stream,
     * drains queued PCM chunks, and pauses/flushes/stops the AudioTrack without blocking on `write()`.
     */
    fun bargeIn() {
        generation.incrementAndGet()
        ttsClient.cancelActiveStream()
        ttsJob?.cancel()
        ttsJob = null
        while (pcmQueue.tryReceive().isSuccess) {
            // Drain queued chunks immediately
        }
        val track = synchronized(trackLock) { audioTrack }
        if (track != null) {
            try {
                if (track.state == AudioTrack.STATE_INITIALIZED) {
                    track.pause()
                    track.flush()
                    track.stop()
                }
            } catch (_: Throwable) {
            }
        }
        setSpeaking(false)
    }

    fun stop() = bargeIn()

    fun release() {
        bargeIn()
        drainJob?.cancel()
        drainJob = null
        pcmQueue.close()
        localTts.stop()
        localTts.shutdown()
        synchronized(trackLock) {
            try {
                audioTrack?.release()
            } catch (_: Throwable) {
            }
            audioTrack = null
        }
    }

    private fun startDrainLoop() {
        drainJob?.cancel()
        drainJob = scope.launch(Dispatchers.IO) {
            while (isActive) {
                val item = pcmQueue.receiveCatching().getOrNull() ?: break
                if (item.generation != generation.get()) continue
                writePcmBlocking(item.generation, item.pcm16Le)
                if (pcmQueue.isEmpty && ttsJob?.isActive != true && item.generation == generation.get()) {
                    setSpeaking(false)
                }
            }
        }
    }

    private fun writePcmBlocking(chunkGen: Int, pcm16Le: ByteArray) {
        if (chunkGen != generation.get()) return
        val track = synchronized(trackLock) {
            if (chunkGen != generation.get()) return
            val t = ensureTrackLocked()
            if (t.playState != AudioTrack.PLAYSTATE_PLAYING) {
                t.play()
            }
            t
        }
        var offset = 0
        while (offset < pcm16Le.size && chunkGen == generation.get()) {
            val written = try {
                track.write(
                    pcm16Le,
                    offset,
                    pcm16Le.size - offset,
                    AudioTrack.WRITE_BLOCKING,
                )
            } catch (_: Throwable) {
                break
            }
            if (written <= 0) break
            offset += written
        }
    }

    private fun ensureTrackLocked(): AudioTrack {
        audioTrack?.let {
            if (it.state == AudioTrack.STATE_INITIALIZED) return it
            it.release()
        }
        val minBuf = AudioTrack.getMinBufferSize(
            SAMPLE_RATE_HZ,
            AudioFormat.CHANNEL_OUT_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
        ).coerceAtLeast(4800)

        val created = AudioTrack.Builder()
            .setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_ASSISTANT)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .build()
            )
            .setAudioFormat(
                AudioFormat.Builder()
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setSampleRate(SAMPLE_RATE_HZ)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                    .build()
            )
            .setTransferMode(AudioTrack.MODE_STREAM)
            .setBufferSizeInBytes(minBuf * 2)
            .build()
        audioTrack = created
        return created
    }

    private fun setSpeaking(active: Boolean) {
        if (speaking.getAndSet(active) != active) {
            onSpeakingChanged(active)
        }
    }
}
