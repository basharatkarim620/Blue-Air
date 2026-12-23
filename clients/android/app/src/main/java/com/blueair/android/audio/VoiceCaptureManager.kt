package com.blueair.android.audio

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Captures 24 kHz 16-bit mono PCM (`audio_in` kind=2) from the Android microphone for push-to-talk.
 */
class VoiceCaptureManager(
    private val scope: CoroutineScope,
    private val onAudioChunk: (ByteArray) -> Unit,
    private val onCaptureStopped: () -> Unit,
    private val onError: (String) -> Unit,
) {
    companion object {
        const val SAMPLE_RATE_HZ = 24000
        const val CHANNEL_CONFIG = AudioFormat.CHANNEL_IN_MONO
        const val AUDIO_FORMAT = AudioFormat.ENCODING_PCM_16BIT
        const val CHUNK_BYTES = 2400 // 50ms at 24kHz PCM16 mono
    }

    private val recording = AtomicBoolean(false)
    private var captureJob: Job? = null

    fun isRecording(): Boolean = recording.get()

    @SuppressLint("MissingPermission")
    fun startPushToTalk(): Boolean {
        if (!recording.compareAndSet(false, true)) return true
        val minBuf = AudioRecord.getMinBufferSize(SAMPLE_RATE_HZ, CHANNEL_CONFIG, AUDIO_FORMAT)
        if (minBuf <= 0) {
            recording.set(false)
            onError("Microphone unsupported at 24kHz PCM16")
            return false
        }
        val bufferSize = maxOf(minBuf * 2, CHUNK_BYTES * 4)
        val recorder = try {
            AudioRecord(
                MediaRecorder.AudioSource.VOICE_RECOGNITION,
                SAMPLE_RATE_HZ,
                CHANNEL_CONFIG,
                AUDIO_FORMAT,
                bufferSize,
            )
        } catch (t: Throwable) {
            recording.set(false)
            onError("Microphone unavailable: ${t.message ?: t::class.simpleName}")
            return false
        }
        if (recorder.state != AudioRecord.STATE_INITIALIZED) {
            recorder.release()
            recording.set(false)
            onError("Microphone failed to initialize")
            return false
        }

        captureJob = scope.launch(Dispatchers.IO) {
            val buf = ByteArray(CHUNK_BYTES)
            try {
                recorder.startRecording()
                while (isActive && recording.get()) {
                    val read = recorder.read(buf, 0, buf.size)
                    if (read > 0) {
                        val evenLen = read and 1.inv()
                        if (evenLen > 0) {
                            onAudioChunk(buf.copyOfRange(0, evenLen))
                        }
                    } else if (read < 0) {
                        onError("AudioRecord read error: $read")
                        break
                    }
                }
            } catch (t: Throwable) {
                if (recording.get()) {
                    onError("Audio capture interrupted: ${t.message ?: t::class.simpleName}")
                }
            } finally {
                try {
                    if (recorder.recordingState == AudioRecord.RECORDSTATE_RECORDING) {
                        recorder.stop()
                    }
                } catch (_: Throwable) {
                }
                recorder.release()
                val wasRecording = recording.getAndSet(false)
                if (wasRecording) {
                    onCaptureStopped()
                }
            }
        }
        return true
    }

    fun stopPushToTalk() {
        val wasRecording = recording.getAndSet(false)
        captureJob?.cancel()
        captureJob = null
        if (wasRecording) {
            onCaptureStopped()
        }
    }
}
