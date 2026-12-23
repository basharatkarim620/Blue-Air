"""Microphone audio, voice activity, speech-to-text, and streaming TTS."""

from .sources import mic_chunks, read_wav, wav_chunks, write_wav
from .stt import FakeSTT, make_stt
from .tts import (
    INDIAN_VOICE_PRESETS,
    ElevenLabsTTS,
    FakeTTS,
    LocalFallbackTTS,
    SpeechController,
    detect_text_language,
    resolve_voice_id,
)
from .vad import EnergyVAD, rms_dbfs
from .voice import VoiceEvent, VoicePipeline

__all__ = [
    "ElevenLabsTTS",
    "EnergyVAD",
    "FakeSTT",
    "FakeTTS",
    "INDIAN_VOICE_PRESETS",
    "LocalFallbackTTS",
    "SpeechController",
    "VoiceEvent",
    "VoicePipeline",
    "detect_text_language",
    "make_stt",
    "mic_chunks",
    "read_wav",
    "resolve_voice_id",
    "rms_dbfs",
    "wav_chunks",
    "write_wav",
]
