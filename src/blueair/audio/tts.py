"""ElevenLabs streaming text-to-speech, offline local fallback, and instant barge-in."""

from __future__ import annotations

import asyncio
import base64
import inspect
import logging
import math
import os
import re
import struct
import subprocess
import sys
import threading
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import httpx

from ..redact import redact

log = logging.getLogger("blueair.audio.tts")

DEFAULT_VOICE_PRESET = "anika"
DEFAULT_OUTPUT_FORMAT = "pcm_24000"
DEFAULT_SAMPLE_RATE = 24000

INDIAN_VOICE_PRESETS: dict[str, dict[str, Any]] = {
    "anika": {
        "id": "anika",
        "voice_id": "EXAVITQu4vr4xnSDxMaL",
        "name": "Anika",
        "gender": "female",
        "accent": "Indian",
        "languages": ("en", "hi", "hinglish"),
        "description": "Warm, clear Indian English and Hindi/Hinglish conversational female voice.",
    },
    "arjun": {
        "id": "arjun",
        "voice_id": "pNInz6obpgDQGcFmaJgB",
        "name": "Arjun",
        "gender": "male",
        "accent": "Indian",
        "languages": ("hi", "hinglish", "en"),
        "description": "Calm, articulate Indian male voice suited for Hindi and Hinglish tasks.",
    },
    "neha": {
        "id": "neha",
        "voice_id": "21m00Tcm4TlvDq8ikWAM",
        "name": "Neha",
        "gender": "female",
        "accent": "Indian",
        "languages": ("hi", "hinglish", "en"),
        "description": "Expressive Indian female voice tuned for Hindi and Hinglish assistant replies.",
    },
    "kabir": {
        "id": "kabir",
        "voice_id": "m5qndnI7u4OAdXhH0Mr5",
        "name": "Kabir",
        "gender": "male",
        "accent": "Indian",
        "languages": ("en", "hinglish", "hi"),
        "description": "Natural Indian English and Hinglish male voice for quick spoken updates.",
    },
}

DEFAULT_VOICE_ID = INDIAN_VOICE_PRESETS[DEFAULT_VOICE_PRESET]["voice_id"]

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097f]")

_STRONG_HINGLISH_RE = re.compile(
    r"\b(?:"
    r"karo|kardo|karna|karenge|karta|karti|kholo|khol|bhejo|likho|batao|dekho|suno|"
    r"neeche|niche|upar|oopar|peeche|piche|aage|wapas|ruko|roko|chhodo|rehne|"
    r"nahi|nahin|haan|theek|thik|accha|acha|kripya|zara|shukriya|dhanyawad|namaste|"
    r"hogaya|ho\s+gaya|samajh|kya|kaise|kahan|kyun|abhi|phir|aur|chalo|jao|aao"
    r")\b",
    re.I,
)

_PARTICLE_HINGLISH_RE = re.compile(
    r"\b(?:"
    r"hai|hain|ho|kiya|mat|band|naya|nayi|bhai|yaar|sab|bas|mera|meri|mere|"
    r"aapka|aapki|tum|hum|yeh|woh|par|mein|ke|ka|ki|ko|pe|se"
    r")\b",
    re.I,
)


def detect_text_language(text: str) -> str:
    """Detect whether reply text is Hindi Devanagari ('hi'), Hinglish ('hinglish'), or English ('en')."""
    if not text or not text.strip():
        return "en"
    if _DEVANAGARI_RE.search(text):
        return "hi"
    if _STRONG_HINGLISH_RE.search(text):
        return "hinglish"
    if len(_PARTICLE_HINGLISH_RE.findall(text)) >= 2:
        return "hinglish"
    return "en"


def resolve_voice_id(voice: str = "", language: str = "", text: str = "") -> str:
    """Resolve a preset name ('anika', 'arjun', 'neha', 'kabir') or ElevenLabs voice ID."""
    cleaned = (voice or "").strip()
    if cleaned:
        preset = INDIAN_VOICE_PRESETS.get(cleaned.lower())
        return preset["voice_id"] if preset is not None else cleaned
    lang = (language or "").strip().lower().replace("_", "-")
    if lang == "hi-latn":
        lang = "hinglish"
    if not lang:
        lang = detect_text_language(text)
    if lang in {"hi", "hinglish", "en"}:
        return INDIAN_VOICE_PRESETS[DEFAULT_VOICE_PRESET]["voice_id"]
    return DEFAULT_VOICE_ID


def _is_cancelled(cancel_event: Any) -> bool:
    if cancel_event is None:
        return False
    is_set = getattr(cancel_event, "is_set", None)
    if callable(is_set):
        return bool(is_set())
    if callable(cancel_event):
        return bool(cancel_event())
    return False


def _synth_tone_pcm16(text: str, *, sample_rate: int = DEFAULT_SAMPLE_RATE, chunk_bytes: int = 1920) -> list[bytes]:
    """Generate clean deterministic 24 kHz mono PCM16 audio chunks without external drivers."""
    chunks_n = max(1, min(8, (len(text) + 15) // 16))
    samples_per_chunk = max(1, chunk_bytes // 2)
    out: list[bytes] = []
    idx = 0
    for _ in range(chunks_n):
        samples = [
            int(
                3200
                * math.sin(2.0 * math.pi * 392.0 * (idx + i) / sample_rate)
                * (0.85 + 0.15 * math.sin(2.0 * math.pi * 4.0 * (idx + i) / sample_rate))
            )
            for i in range(samples_per_chunk)
        ]
        idx += samples_per_chunk
        out.append(struct.pack(f"<{samples_per_chunk}h", *samples))
    return out


def _try_windows_sapi_pcm(text: str, sample_rate: int = DEFAULT_SAMPLE_RATE) -> bytes | None:
    """Synthesize spoken text to 24 kHz mono PCM16 via Windows System.Speech if available."""
    if sys.platform != "win32" or not text.strip():
        return None
    ps_script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$ms = New-Object System.IO.MemoryStream; "
        f"$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo({int(sample_rate)}, "
        "[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, "
        "[System.Speech.AudioFormat.AudioChannel]::Mono); "
        "$s.SetOutputToAudioStream($ms, $fmt); "
        "$s.Speak($env:BLUEAIR_TTS_TEXT); "
        "$s.SetOutputToNull(); "
        "$bytes = $ms.ToArray(); "
        "$s.Dispose(); $ms.Dispose(); "
        "[Convert]::ToBase64String($bytes)"
    )
    encoded = base64.b64encode(ps_script.encode("utf-16le")).decode("ascii")
    env = {**os.environ, "BLUEAIR_TTS_TEXT": text[:500]}
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            capture_output=True,
            text=True,
            timeout=5.0,
            env=env,
            creationflags=creationflags,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        raw = base64.b64decode(proc.stdout.strip())
        even_len = len(raw) & ~1
        return raw[:even_len] if even_len >= 2 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


class LocalFallbackTTS:
    """Offline local TTS fallback using Windows SAPI when requested or deterministic 24kHz PCM16."""

    def __init__(
        self,
        *,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        chunk_bytes: int = 1920,
        chunk_delay: float = 0.0,
        use_sapi: bool = sys.platform == "win32",
    ) -> None:
        self.sample_rate = int(sample_rate)
        self.chunk_bytes = max(2, int(chunk_bytes) & ~1)
        self.chunk_delay = float(chunk_delay)
        self.use_sapi = bool(use_sapi)
        self.calls: list[tuple[str, str, str]] = []

    async def stream_pcm(
        self,
        text: str,
        *,
        language: str = "",
        voice_id: str = "",
        cancel_event: Any = None,
        prefer_sapi: bool | None = None,
    ) -> AsyncIterator[bytes]:
        spoken = (text or "").strip()
        if not spoken or _is_cancelled(cancel_event):
            return
        detected = language or detect_text_language(spoken)
        self.calls.append((spoken, detected, resolve_voice_id(voice_id, detected, spoken)))

        want_sapi = self.use_sapi if prefer_sapi is None else prefer_sapi
        if want_sapi and sys.platform == "win32" and not os.environ.get("PYTEST_CURRENT_TEST"):
            pcm = await asyncio.to_thread(_try_windows_sapi_pcm, spoken, self.sample_rate)
            if pcm and not _is_cancelled(cancel_event):
                for offset in range(0, len(pcm), self.chunk_bytes):
                    if _is_cancelled(cancel_event):
                        return
                    chunk = pcm[offset : offset + self.chunk_bytes]
                    even_len = len(chunk) & ~1
                    if even_len:
                        yield chunk[:even_len]
                    if self.chunk_delay > 0:
                        await asyncio.sleep(self.chunk_delay)
                return

        chunks = await asyncio.to_thread(
            _synth_tone_pcm16,
            spoken,
            sample_rate=self.sample_rate,
            chunk_bytes=self.chunk_bytes,
        )
        for chunk in chunks:
            if _is_cancelled(cancel_event):
                break
            yield chunk
            if self.chunk_delay > 0:
                await asyncio.sleep(self.chunk_delay)


class ElevenLabsTTS:
    """Streams raw 24 kHz 16-bit signed little-endian PCM from ElevenLabs TTS."""

    def __init__(
        self,
        *,
        api_key: str = "",
        base_url: str = "https://api.elevenlabs.io/v1",
        voice_id: str = "",
        model_id: str = "eleven_flash_v2_5",
        stability: float = 0.45,
        similarity_boost: float = 0.78,
        style: float = 0.15,
        output_format: str = DEFAULT_OUTPUT_FORMAT,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        timeout: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_key = api_key or ""
        self.base_url = (base_url or "https://api.elevenlabs.io/v1").rstrip("/")
        self.voice_id = voice_id or ""
        self.model_id = model_id or "eleven_flash_v2_5"
        self.stability = float(stability)
        self.similarity_boost = float(similarity_boost)
        self.style = float(style)
        self.output_format = output_format or DEFAULT_OUTPUT_FORMAT
        self.sample_rate = int(sample_rate)
        self.timeout = float(timeout)
        self.transport = transport
        self.client = client
        self.last_error_reason: str = ""

    async def stream_pcm(
        self,
        text: str,
        *,
        language: str = "",
        voice_id: str = "",
        cancel_event: Any = None,
    ) -> AsyncIterator[bytes]:
        self.last_error_reason = ""
        spoken = (text or "").strip()
        if not spoken:
            return
        if not self.api_key.strip():
            self.last_error_reason = "missing_api_key"
            log.debug("ElevenLabs TTS skipped: no API key configured")
            return
        if _is_cancelled(cancel_event):
            return

        resolved_voice = resolve_voice_id(voice_id or self.voice_id, language, spoken)
        detected_lang = (language or "").strip().lower().replace("_", "-")
        if not detected_lang:
            detected_lang = detect_text_language(spoken)

        url = f"{self.base_url}/text-to-speech/{resolved_voice}/stream"
        headers = {
            "xi-api-key": self.api_key,
            "Accept": "audio/pcm",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "text": spoken,
            "model_id": self.model_id,
            "voice_settings": {
                "stability": self.stability,
                "similarity_boost": self.similarity_boost,
                "style": self.style,
                "use_speaker_boost": True,
            },
        }
        if detected_lang in {"hi", "en"}:
            payload["language_code"] = detected_lang

        carry = b""
        owns_client = self.client is None
        client = self.client or httpx.AsyncClient(timeout=self.timeout, transport=self.transport)
        try:
            async with client.stream(
                "POST",
                url,
                params={"output_format": self.output_format},
                headers=headers,
                json=payload,
            ) as resp:
                if resp.status_code >= 400:
                    self.last_error_reason = f"http_{resp.status_code}"
                    raw_err = (await resp.aread()).decode("utf-8", errors="replace")[:200]
                    body = redact(raw_err).replace(self.api_key, "[redacted]") if self.api_key else redact(raw_err)
                    log.warning("ElevenLabs TTS HTTP %s: %s", resp.status_code, body)
                    return
                async for chunk in resp.aiter_bytes(chunk_size=4096):
                    if _is_cancelled(cancel_event):
                        break
                    if not chunk:
                        continue
                    buf = carry + chunk
                    even_len = len(buf) & ~1
                    if even_len:
                        yield buf[:even_len]
                    carry = buf[even_len:]
        except asyncio.CancelledError:
            raise
        except httpx.TimeoutException as exc:
            self.last_error_reason = "timeout"
            log.warning("ElevenLabs TTS timed out: %s", type(exc).__name__)
            return
        except (httpx.HTTPError, OSError) as exc:
            self.last_error_reason = "network_error"
            log.warning("ElevenLabs TTS request failed: %s", redact(str(exc)))
            return
        finally:
            if owns_client:
                await client.aclose()


class FakeTTS:
    """Deterministic offline PCM16 synthesizer for tests without network access."""

    def __init__(
        self,
        *,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        chunk_bytes: int = 1920,
        chunk_delay: float = 0.0,
        frequency_hz: float = 440.0,
    ) -> None:
        self.sample_rate = int(sample_rate)
        self.chunk_bytes = max(2, int(chunk_bytes) & ~1)
        self.chunk_delay = float(chunk_delay)
        self.frequency_hz = float(frequency_hz)
        self.calls: list[tuple[str, str, str]] = []

    async def stream_pcm(
        self,
        text: str,
        *,
        language: str = "",
        voice_id: str = "",
        cancel_event: Any = None,
    ) -> AsyncIterator[bytes]:
        spoken = (text or "").strip()
        if not spoken:
            return
        resolved_voice = resolve_voice_id(voice_id, language, spoken)
        self.calls.append((spoken, language or detect_text_language(spoken), resolved_voice))

        chunks = max(1, min(8, (len(spoken) + 15) // 16))
        samples_per_chunk = self.chunk_bytes // 2
        sample_index = 0
        for _ in range(chunks):
            if _is_cancelled(cancel_event):
                break
            samples = [
                int(4000 * math.sin(2.0 * math.pi * self.frequency_hz * (sample_index + i) / self.sample_rate))
                for i in range(samples_per_chunk)
            ]
            sample_index += samples_per_chunk
            yield struct.pack(f"<{samples_per_chunk}h", *samples)
            if self.chunk_delay > 0:
                await asyncio.sleep(self.chunk_delay)


PCMCallback = Callable[[bytes], Awaitable[None] | None]


async def _call_pcm_sink(fn: PCMCallback | None, chunk: bytes) -> None:
    if fn is None or not chunk:
        return
    result = fn(chunk)
    if inspect.isawaitable(result):
        await result


class SpeechController:
    """Coordinates ElevenLabs/local streaming TTS playback and synchronous instant barge-in."""

    def __init__(
        self,
        provider: ElevenLabsTTS | FakeTTS | LocalFallbackTTS | Any | None = None,
        *,
        fallback_provider: LocalFallbackTTS | Any | None = None,
        enabled: bool = True,
        voice_id: str = "",
        sample_rate: int = DEFAULT_SAMPLE_RATE,
    ) -> None:
        self.provider = provider
        self.fallback_provider = fallback_provider
        self.enabled = bool(enabled and (provider is not None or fallback_provider is not None))
        self.voice_id = voice_id
        self.sample_rate = int(sample_rate)
        self._lock = threading.RLock()
        self._generation = 0
        self._speaking = False
        self._barge_in_count = 0
        self._last_text = ""
        self.last_backend: str = ""
        self.last_fallback_reason: str = ""
        self.fallback_count: int = 0
        self._cancel_thread = threading.Event()
        self._cancel_async: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._task: asyncio.Task[bool] | None = None
        self._stop_hooks: list[Callable[[], Any]] = []

    @classmethod
    def from_config(
        cls,
        cfg: Any,
        *,
        provider: Any | None = None,
        fallback_provider: Any | None = None,
    ) -> SpeechController:
        tts_mode = (getattr(cfg, "tts", "elevenlabs") or "").strip().lower()
        voice_id = getattr(cfg, "tts_voice_id", "") or ""
        local_fb = fallback_provider if fallback_provider is not None else LocalFallbackTTS()
        if provider is not None:
            return cls(
                provider=provider,
                fallback_provider=local_fb,
                enabled=tts_mode not in {"", "off", "false", "none", "disabled"},
                voice_id=voice_id,
            )
        if tts_mode in {"", "off", "false", "none", "disabled"}:
            return cls(provider=None, fallback_provider=None, enabled=False, voice_id=voice_id)
        if tts_mode == "fake":
            return cls(provider=FakeTTS(), fallback_provider=local_fb, enabled=True, voice_id=voice_id)
        if tts_mode in {"local", "local_fallback"}:
            return cls(provider=local_fb, fallback_provider=None, enabled=True, voice_id=voice_id)

        api_key = ""
        if hasattr(cfg, "api_key") and callable(cfg.api_key):
            api_key = cfg.api_key("elevenlabs") or ""
        if not api_key:
            api_key = os.environ.get("ELEVENLABS_API_KEY") or os.environ.get("BLUEAIR_ELEVENLABS_API_KEY") or ""
        base_url = "https://api.elevenlabs.io/v1"
        if hasattr(cfg, "base_url") and callable(cfg.base_url):
            base_url = cfg.base_url("elevenlabs") or base_url

        el = ElevenLabsTTS(
            api_key=api_key,
            base_url=base_url,
            voice_id=voice_id,
            model_id=getattr(cfg, "tts_model_id", "eleven_flash_v2_5") or "eleven_flash_v2_5",
            stability=float(getattr(cfg, "tts_stability", 0.45)),
            similarity_boost=float(getattr(cfg, "tts_similarity", 0.78)),
            style=float(getattr(cfg, "tts_style", 0.15)),
        )
        return cls(provider=el, fallback_provider=local_fb, enabled=True, voice_id=voice_id)

    @property
    def speaking(self) -> bool:
        with self._lock:
            return self._speaking

    @property
    def barge_in_count(self) -> int:
        with self._lock:
            return self._barge_in_count

    @property
    def last_text(self) -> str:
        with self._lock:
            return self._last_text

    def register_stop_hook(self, fn: Callable[[], Any]) -> Callable[[], None]:
        """Register a callback invoked immediately on barge_in() or stop()."""
        with self._lock:
            if fn not in self._stop_hooks:
                self._stop_hooks.append(fn)

        def _unregister() -> None:
            with self._lock:
                if fn in self._stop_hooks:
                    self._stop_hooks.remove(fn)

        return _unregister

    def _run_stop_hooks(self) -> None:
        with self._lock:
            hooks = list(self._stop_hooks)
        for fn in hooks:
            try:
                res = fn()
                if inspect.isawaitable(res):
                    try:
                        loop = asyncio.get_running_loop()
                        loop.create_task(res)
                    except RuntimeError:
                        close = getattr(res, "close", None)
                        if callable(close):
                            close()
            except Exception as exc:  # noqa: BLE001
                log.debug("TTS stop hook failed: %s", exc)

    def _trigger_cancel_locked(
        self,
        *,
        exclude_task: asyncio.Task[Any] | None = None,
    ) -> tuple[bool, asyncio.Task[bool] | None]:
        task = self._task
        if exclude_task is not None and task is exclude_task:
            task = None
        else:
            self._task = None
        was_speaking = self._speaking or (task is not None and not task.done())
        self._generation += 1
        self._speaking = False
        self._cancel_thread.set()
        async_ev = self._cancel_async
        loop = self._loop
        if async_ev is not None and loop is not None:
            try:
                running = asyncio.get_running_loop()
            except RuntimeError:
                running = None
            if running is loop:
                async_ev.set()
            elif not loop.is_closed():
                loop.call_soon_threadsafe(async_ev.set)
        return was_speaking, task

    def barge_in(self) -> bool:
        """Immediately cancel any active speech stream (ElevenLabs or fallback) and invoke stop hooks."""
        with self._lock:
            was_speaking, task = self._trigger_cancel_locked()
            if was_speaking:
                self._barge_in_count += 1
        if task is not None and not task.done():
            loop = self._loop
            try:
                running_loop = asyncio.get_running_loop()
                current_task = asyncio.current_task()
            except RuntimeError:
                running_loop = None
                current_task = None
            if task is not current_task:
                if loop is None or running_loop is loop:
                    task.cancel()
                elif not loop.is_closed():
                    loop.call_soon_threadsafe(task.cancel)
        self._run_stop_hooks()
        return was_speaking

    def stop(self) -> bool:
        """Stop active speech synthesis and flush playback sinks."""
        return self.barge_in()

    def _backend_label(self, provider: Any) -> str:
        if isinstance(provider, LocalFallbackTTS):
            return "local_fallback"
        if isinstance(provider, FakeTTS):
            return "fake"
        return "elevenlabs"

    async def _pump_stream(
        self,
        stream: AsyncIterator[bytes],
        *,
        emit_pcm: PCMCallback | None,
        local_sink: PCMCallback | None,
        is_aborted: Callable[[], bool],
    ) -> bool:
        emitted_any = False
        async for chunk in stream:
            if is_aborted():
                return False
            if not chunk:
                continue
            emitted_any = True
            if emit_pcm is not None:
                await _call_pcm_sink(emit_pcm, chunk)
                if is_aborted():
                    return False
            if local_sink is not None:
                await _call_pcm_sink(local_sink, chunk)
        return emitted_any and not is_aborted()

    async def speak(
        self,
        text: str,
        *,
        emit_pcm: PCMCallback | None = None,
        local_sink: PCMCallback | None = None,
        language: str = "",
        voice_id: str = "",
    ) -> bool:
        spoken = (text or "").strip()
        if not spoken or not self.enabled:
            return False

        loop = asyncio.get_running_loop()
        current_task = asyncio.current_task()
        cancel_async = asyncio.Event()
        with self._lock:
            _, prev_task = self._trigger_cancel_locked(exclude_task=current_task)
            self._generation += 1
            my_gen = self._generation
            cancel_thread = threading.Event()
            self._cancel_thread = cancel_thread
            self._cancel_async = cancel_async
            self._loop = loop
            self._speaking = True
            self._last_text = spoken
        if prev_task is not None and not prev_task.done():
            prev_task.cancel()
            self._run_stop_hooks()

        def _is_aborted() -> bool:
            return cancel_thread.is_set() or cancel_async.is_set() or self._generation != my_gen

        resolved_voice = voice_id or self.voice_id
        fallback_reason = ""
        try:
            if self.provider is not None:
                if isinstance(self.provider, ElevenLabsTTS) and not (self.provider.api_key or "").strip():
                    fallback_reason = "missing_api_key"
                else:
                    try:
                        stream = self.provider.stream_pcm(
                            spoken,
                            language=language,
                            voice_id=resolved_voice,
                            cancel_event=_is_aborted,
                        )
                        if await self._pump_stream(
                            stream,
                            emit_pcm=emit_pcm,
                            local_sink=local_sink,
                            is_aborted=_is_aborted,
                        ):
                            self.last_backend = self._backend_label(self.provider)
                            self.last_fallback_reason = ""
                            return True
                        if _is_aborted():
                            return False
                        fallback_reason = getattr(self.provider, "last_error_reason", "") or "empty_stream"
                    except asyncio.CancelledError:
                        return False
                    except Exception as exc:  # noqa: BLE001
                        log.warning("TTS primary provider failed cleanly: %s", redact(str(exc)))
                        fallback_reason = "provider_error"

            if self.fallback_provider is None or _is_aborted():
                return False

            self.fallback_count += 1
            self.last_backend = "local_fallback"
            self.last_fallback_reason = fallback_reason or "fallback"

            fb_kwargs: dict[str, Any] = {
                "language": language,
                "voice_id": resolved_voice,
                "cancel_event": _is_aborted,
            }
            if isinstance(self.fallback_provider, LocalFallbackTTS) and local_sink is not None:
                fb_kwargs["prefer_sapi"] = True
            fb_stream = self.fallback_provider.stream_pcm(spoken, **fb_kwargs)
            return await self._pump_stream(
                fb_stream,
                emit_pcm=emit_pcm,
                local_sink=local_sink,
                is_aborted=_is_aborted,
            )
        except asyncio.CancelledError:
            return False
        finally:
            with self._lock:
                if self._generation == my_gen:
                    self._speaking = False

    def start_speaking(
        self,
        text: str,
        *,
        emit_pcm: PCMCallback | None = None,
        local_sink: PCMCallback | None = None,
        language: str = "",
        voice_id: str = "",
    ) -> asyncio.Task[bool] | None:
        spoken = (text or "").strip()
        if not spoken or not self.enabled:
            return None
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return None
        with self._lock:
            _, prev_task = self._trigger_cancel_locked()
            self._loop = loop
        if prev_task is not None and not prev_task.done():
            prev_task.cancel()
            self._run_stop_hooks()

        task = loop.create_task(
            self.speak(
                spoken,
                emit_pcm=emit_pcm,
                local_sink=local_sink,
                language=language,
                voice_id=voice_id,
            )
        )
        with self._lock:
            self._task = task

        def _cleanup(done: asyncio.Task[bool]) -> None:
            with self._lock:
                if self._task is done:
                    self._task = None
            if not done.cancelled():
                exc = done.exception()
                if exc is not None:
                    log.debug("TTS background task error: %s", exc)

        task.add_done_callback(_cleanup)
        return task


__all__ = [
    "DEFAULT_OUTPUT_FORMAT",
    "DEFAULT_SAMPLE_RATE",
    "DEFAULT_VOICE_ID",
    "DEFAULT_VOICE_PRESET",
    "ElevenLabsTTS",
    "FakeTTS",
    "INDIAN_VOICE_PRESETS",
    "LocalFallbackTTS",
    "SpeechController",
    "detect_text_language",
    "resolve_voice_id",
]
