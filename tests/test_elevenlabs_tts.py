"""Tests for ElevenLabs streaming TTS, Indian voices, local fallback, barge-in, and WireSink voice_out."""

from __future__ import annotations

import asyncio
import json
import logging
import struct

import httpx
import pytest

from blueair.audio.tts import (
    DEFAULT_OUTPUT_FORMAT,
    DEFAULT_SAMPLE_RATE,
    DEFAULT_VOICE_ID,
    INDIAN_VOICE_PRESETS,
    ElevenLabsTTS,
    FakeTTS,
    LocalFallbackTTS,
    SpeechController,
    detect_text_language,
    resolve_voice_id,
)
from blueair.commands import parse_line
from blueair.config import Config
from blueair.server.dispatch import WireSink
from blueair.server.session import HEADER, Session
from blueair.types import Frame


def test_indian_voice_presets_language_detection_and_resolution() -> None:
    assert {"anika", "arjun", "neha", "kabir"}.issubset(INDIAN_VOICE_PRESETS.keys())
    for preset_key, meta in INDIAN_VOICE_PRESETS.items():
        assert meta["voice_id"]
        assert meta["accent"] == "Indian"
        assert resolve_voice_id(preset_key) == meta["voice_id"]

    assert detect_text_language("नमस्ते दोस्त, मैं मदद कर सकता हूँ") == "hi"
    assert detect_text_language("Chrome kholo aur neeche scroll karo") == "hinglish"
    assert detect_text_language("Open Chrome and scroll down") == "en"

    assert resolve_voice_id("", "hi", "नमस्ते") == DEFAULT_VOICE_ID
    assert resolve_voice_id("", "hinglish", "Chrome kholo") == DEFAULT_VOICE_ID
    assert resolve_voice_id("", "hi-Latn", "band karo") == DEFAULT_VOICE_ID
    assert resolve_voice_id("custom-voice-xyz", "en", "Hello") == "custom-voice-xyz"


def test_elevenlabs_streaming_pcm16_24khz_via_mock_transport() -> None:
    captured_requests: list[httpx.Request] = []
    sample_pcm = struct.pack("<8h", -1200, -600, 0, 600, 1200, 600, 0, -600)
    # Split across odd byte boundaries (5, 7, 4) to exercise 2-byte PCM16 framing carry.
    split_chunks = [sample_pcm[:5], sample_pcm[5:12], sample_pcm[12:]]

    class _ChunkedStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            for c in split_chunks:
                yield c

    def _handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        return httpx.Response(200, headers={"content-type": "audio/pcm"}, stream=_ChunkedStream())

    tts = ElevenLabsTTS(
        api_key="sk_el_test_key_12345",
        voice_id="arjun",
        model_id="eleven_flash_v2_5",
        output_format=DEFAULT_OUTPUT_FORMAT,
        sample_rate=DEFAULT_SAMPLE_RATE,
        transport=httpx.MockTransport(_handler),
    )

    async def run() -> list[bytes]:
        out: list[bytes] = []
        async for chunk in tts.stream_pcm("Chrome khul gaya hai", language="hi"):
            out.append(chunk)
        return out

    chunks = asyncio.run(run())
    assert len(captured_requests) == 1
    req = captured_requests[0]
    expected_vid = INDIAN_VOICE_PRESETS["arjun"]["voice_id"]
    assert req.url.path == f"/v1/text-to-speech/{expected_vid}/stream"
    assert req.url.params.get("output_format") == "pcm_24000"
    assert req.headers["xi-api-key"] == "sk_el_test_key_12345"
    assert req.headers["accept"] == "audio/pcm"
    body = json.loads(req.content.decode("utf-8"))
    assert body["model_id"] == "eleven_flash_v2_5"
    assert body["language_code"] == "hi"
    assert "voice_settings" in body

    # Every yielded chunk must be even-length PCM16 frames, reconstructing the original stream.
    assert chunks and all(len(c) % 2 == 0 and len(c) > 0 for c in chunks)
    assert b"".join(chunks) == sample_pcm


@pytest.mark.parametrize(
    ("mode", "api_key", "expected_reason"),
    [
        ("missing_key", "", "missing_api_key"),
        ("http_401", "sk_el_super_secret_key", "http_401"),
        ("http_500", "sk_el_super_secret_key", "http_500"),
        ("timeout", "sk_el_super_secret_key", "timeout"),
        ("network", "sk_el_super_secret_key", "network_error"),
    ],
)
def test_elevenlabs_failures_fall_back_gracefully_without_leaking_keys(
    mode: str,
    api_key: str,
    expected_reason: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        if mode == "http_401":
            return httpx.Response(401, text=f"Invalid xi-api-key {api_key}")
        if mode == "http_500":
            return httpx.Response(500, text="ElevenLabs upstream error")
        if mode == "timeout":
            raise httpx.ReadTimeout("timed out reading stream", request=request)
        if mode == "network":
            raise httpx.ConnectError("offline", request=request)
        raise AssertionError(f"unexpected handler call for {mode}")

    el = ElevenLabsTTS(
        api_key=api_key,
        transport=httpx.MockTransport(_handler),
    )
    fallback = LocalFallbackTTS(use_sapi=False, chunk_bytes=960)
    ctrl = SpeechController(provider=el, fallback_provider=fallback)
    received: list[bytes] = []

    with caplog.at_level(logging.DEBUG):
        ok = asyncio.run(ctrl.speak("Main Notepad khol raha hoon", emit_pcm=received.append, language="hinglish"))

    assert ok is True
    assert ctrl.last_backend == "local_fallback"
    assert ctrl.last_fallback_reason == expected_reason
    assert ctrl.fallback_count == 1
    assert received and all(len(c) % 2 == 0 and len(c) > 0 for c in received)
    assert len(fallback.calls) == 1
    if api_key:
        assert api_key not in caplog.text


def test_speech_controller_instant_barge_in_cancels_active_stream_and_runs_hooks() -> None:
    fake = FakeTTS(chunk_bytes=960, chunk_delay=0.05)
    ctrl = SpeechController(provider=fake, fallback_provider=LocalFallbackTTS(use_sapi=False))
    hook_calls: list[str] = []
    emitted: list[bytes] = []
    ctrl.register_stop_hook(lambda: hook_calls.append("flushed"))

    async def _on_chunk(chunk: bytes) -> None:
        emitted.append(chunk)
        # Interrupt playback immediately after the very first chunk arrives.
        ctrl.barge_in()

    async def run() -> bool:
        task = ctrl.start_speaking(
            "Yeh ek lamba jawaab hai jo barge-in par turant rukna chahiye.",
            emit_pcm=_on_chunk,
        )
        assert task is not None
        return await task

    completed = asyncio.run(run())
    assert completed is False
    assert len(emitted) == 1
    assert ctrl.speaking is False
    assert ctrl.barge_in_count >= 1
    assert "flushed" in hook_calls


def test_wiresink_say_emits_say_event_and_voice_out_binary_frames() -> None:
    sent_json: list[dict] = []
    sent_binary: list[bytes] = []
    local_audio: list[bytes] = []

    class _MockWS:
        async def send(self, payload) -> None:
            if isinstance(payload, (bytes, bytearray)):
                sent_binary.append(bytes(payload))
            else:
                sent_json.append(json.loads(payload))

    cfg = Config(
        provider="fake:demo",
        decider="local",
        tts="fake",
        tts_voice_id="anika",
        tts_local_playback=True,
    )

    async def run() -> None:
        session = Session(cfg, ws=_MockWS())
        session.capabilities = {"voice.out"}
        session.local = True
        session.local_audio_sink = local_audio.append
        sink = WireSink(session, scripted=False)
        frame = Frame(jpeg=b"\xff\xd8\xff\xd9", width=128, height=72, t=0.0)
        cmd = parse_line('say "Namaste, Notepad khul gaya hai"')
        res = await sink.execute(cmd, frame)
        assert res.error is None
        task = session.speech._task
        if task is not None:
            await task

    asyncio.run(run())

    say_events = [ev for ev in sent_json if ev.get("type") == "say"]
    assert len(say_events) == 1
    assert say_events[0]["data"]["text"] == "Namaste, Notepad khul gaya hai"

    assert len(sent_binary) >= 1
    assert len(local_audio) == len(sent_binary)
    for pkt in sent_binary:
        assert len(pkt) > HEADER.size
        kind, ts, seq = HEADER.unpack(pkt[: HEADER.size])
        pcm = pkt[HEADER.size :]
        assert kind == 3  # voice_out
        assert ts >= 0.0
        assert seq >= 1
        assert len(pcm) % 2 == 0 and len(pcm) > 0
