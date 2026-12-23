"""Win32 winmm.dll PCM16 24 kHz mono audio I/O with instant barge-in and safe fallbacks.

Primary backend on Windows uses pure-Python ctypes against `winmm.dll` (`waveIn`
for push-to-talk capture and `waveOut` for streaming PCM16 playback with
instant `waveOutReset()` on barge-in/stop). Uses `sounddevice` only if already
installed and WinMM is unavailable/unselected; falls back safely to mock/null
devices on non-Windows or when no audio hardware is attached.
"""

from __future__ import annotations

import collections
import ctypes
from ctypes import wintypes
import sys
import threading
from dataclasses import dataclass
from typing import Callable, Protocol

SAMPLE_RATE = 24000
CHANNELS = 1
SAMPLE_WIDTH = 2  # 16-bit PCM
WAVE_FORMAT_PCM = 1
WAVE_MAPPER = 0xFFFFFFFF

WHDR_DONE = 0x00000001
WHDR_PREPARED = 0x00000002
CALLBACK_EVENT = 0x00050000
WAIT_OBJECT_0 = 0x00000000
WAIT_TIMEOUT = 0x00000102
INFINITE = 0xFFFFFFFF


class WAVEFORMATEX(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("wFormatTag", wintypes.WORD),
        ("nChannels", wintypes.WORD),
        ("nSamplesPerSec", wintypes.DWORD),
        ("nAvgBytesPerSec", wintypes.DWORD),
        ("nBlockAlign", wintypes.WORD),
        ("wBitsPerSample", wintypes.WORD),
        ("cbSize", wintypes.WORD),
    ]


class WAVEHDR(ctypes.Structure):
    _fields_ = [
        ("lpData", ctypes.c_void_p),
        ("dwBufferLength", wintypes.DWORD),
        ("dwBytesRecorded", wintypes.DWORD),
        ("dwUser", ctypes.c_size_t),
        ("dwFlags", wintypes.DWORD),
        ("dwLoops", wintypes.DWORD),
        ("lpNext", ctypes.c_void_p),
        ("reserved", ctypes.c_size_t),
    ]


@dataclass(frozen=True)
class AudioDeviceInfo:
    index: int
    name: str
    direction: str  # "input" | "output"


class AudioOutput(Protocol):
    backend_name: str

    @property
    def is_playing(self) -> bool: ...

    def start(self) -> None: ...
    def write(self, pcm: bytes) -> bool: ...
    def barge_in(self) -> None: ...
    def stop(self) -> None: ...
    def close(self) -> None: ...


class AudioInput(Protocol):
    backend_name: str

    @property
    def is_capturing(self) -> bool: ...

    def start(self, on_chunk: Callable[[bytes], None] | None = None) -> None: ...
    def stop(self) -> bytes: ...
    def close(self) -> None: ...


def _load_win32_audio_libs():
    if sys.platform != "win32":
        return None, None
    winmm = ctypes.WinDLL("winmm")
    kernel32 = ctypes.WinDLL("kernel32")

    winmm.waveOutGetNumDevs.argtypes = []
    winmm.waveOutGetNumDevs.restype = wintypes.UINT
    winmm.waveInGetNumDevs.argtypes = []
    winmm.waveInGetNumDevs.restype = wintypes.UINT

    winmm.waveOutOpen.argtypes = [
        ctypes.POINTER(wintypes.HANDLE),
        wintypes.UINT,
        ctypes.POINTER(WAVEFORMATEX),
        ctypes.c_size_t,
        ctypes.c_size_t,
        wintypes.DWORD,
    ]
    winmm.waveOutOpen.restype = wintypes.UINT
    winmm.waveOutPrepareHeader.argtypes = [wintypes.HANDLE, ctypes.POINTER(WAVEHDR), wintypes.UINT]
    winmm.waveOutPrepareHeader.restype = wintypes.UINT
    winmm.waveOutWrite.argtypes = [wintypes.HANDLE, ctypes.POINTER(WAVEHDR), wintypes.UINT]
    winmm.waveOutWrite.restype = wintypes.UINT
    winmm.waveOutUnprepareHeader.argtypes = [wintypes.HANDLE, ctypes.POINTER(WAVEHDR), wintypes.UINT]
    winmm.waveOutUnprepareHeader.restype = wintypes.UINT
    winmm.waveOutReset.argtypes = [wintypes.HANDLE]
    winmm.waveOutReset.restype = wintypes.UINT
    winmm.waveOutClose.argtypes = [wintypes.HANDLE]
    winmm.waveOutClose.restype = wintypes.UINT

    winmm.waveInOpen.argtypes = [
        ctypes.POINTER(wintypes.HANDLE),
        wintypes.UINT,
        ctypes.POINTER(WAVEFORMATEX),
        ctypes.c_size_t,
        ctypes.c_size_t,
        wintypes.DWORD,
    ]
    winmm.waveInOpen.restype = wintypes.UINT
    winmm.waveInPrepareHeader.argtypes = [wintypes.HANDLE, ctypes.POINTER(WAVEHDR), wintypes.UINT]
    winmm.waveInPrepareHeader.restype = wintypes.UINT
    winmm.waveInAddBuffer.argtypes = [wintypes.HANDLE, ctypes.POINTER(WAVEHDR), wintypes.UINT]
    winmm.waveInAddBuffer.restype = wintypes.UINT
    winmm.waveInUnprepareHeader.argtypes = [wintypes.HANDLE, ctypes.POINTER(WAVEHDR), wintypes.UINT]
    winmm.waveInUnprepareHeader.restype = wintypes.UINT
    winmm.waveInStart.argtypes = [wintypes.HANDLE]
    winmm.waveInStart.restype = wintypes.UINT
    winmm.waveInStop.argtypes = [wintypes.HANDLE]
    winmm.waveInStop.restype = wintypes.UINT
    winmm.waveInReset.argtypes = [wintypes.HANDLE]
    winmm.waveInReset.restype = wintypes.UINT
    winmm.waveInClose.argtypes = [wintypes.HANDLE]
    winmm.waveInClose.restype = wintypes.UINT

    kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateEventW.restype = wintypes.HANDLE
    kernel32.SetEvent.argtypes = [wintypes.HANDLE]
    kernel32.SetEvent.restype = wintypes.BOOL
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    return winmm, kernel32


def winmm_available() -> bool:
    if sys.platform != "win32":
        return False
    try:
        winmm, _ = _load_win32_audio_libs()
        return winmm is not None
    except OSError:
        return False


def has_winmm_output_device() -> bool:
    try:
        winmm, _ = _load_win32_audio_libs()
        return bool(winmm and winmm.waveOutGetNumDevs() > 0)
    except OSError:
        return False


def has_winmm_input_device() -> bool:
    try:
        winmm, _ = _load_win32_audio_libs()
        return bool(winmm and winmm.waveInGetNumDevs() > 0)
    except OSError:
        return False


def _pcm_format(rate: int = SAMPLE_RATE, channels: int = CHANNELS) -> WAVEFORMATEX:
    block_align = channels * SAMPLE_WIDTH
    return WAVEFORMATEX(
        wFormatTag=WAVE_FORMAT_PCM,
        nChannels=channels,
        nSamplesPerSec=rate,
        nAvgBytesPerSec=rate * block_align,
        nBlockAlign=block_align,
        wBitsPerSample=SAMPLE_WIDTH * 8,
        cbSize=0,
    )


class WinMMWaveOut:
    """Streaming 24 kHz mono PCM16 playback via Win32 winmm.dll with instant waveOutReset()."""

    backend_name = "winmm"

    def __init__(self, rate: int = SAMPLE_RATE, channels: int = CHANNELS) -> None:
        winmm, kernel32 = _load_win32_audio_libs()
        if winmm is None or kernel32 is None:
            raise RuntimeError("winmm.dll is only available on Windows")
        self._winmm = winmm
        self._kernel32 = kernel32
        self.rate = rate
        self.channels = channels
        self._lock = threading.Lock()
        self._hwo: wintypes.HANDLE | None = None
        self._event: wintypes.HANDLE | None = None
        self._stop_flag = False
        self._generation = 0
        # Hold ctypes buffers & headers alive until WHDR_DONE and UnprepareHeader complete.
        self._inflight: collections.deque[tuple[WAVEHDR, ctypes.Array[ctypes.c_char]]] = collections.deque()
        self._reaper: threading.Thread | None = None

    @property
    def is_playing(self) -> bool:
        with self._lock:
            return bool(self._inflight)

    @property
    def generation(self) -> int:
        with self._lock:
            return self._generation

    def start(self) -> None:
        with self._lock:
            self.start_locked()

    def _reap_done_locked(self) -> None:
        if self._hwo is None:
            return
        remaining: collections.deque[tuple[WAVEHDR, ctypes.Array[ctypes.c_char]]] = collections.deque()
        while self._inflight:
            hdr, buf = self._inflight.popleft()
            if hdr.dwFlags & WHDR_DONE:
                if hdr.dwFlags & WHDR_PREPARED:
                    self._winmm.waveOutUnprepareHeader(self._hwo, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR))
            else:
                remaining.append((hdr, buf))
        self._inflight = remaining

    def _reap_loop(self) -> None:
        while True:
            with self._lock:
                ev = self._event
                stopping = self._stop_flag
                self._reap_done_locked()
                if stopping and not self._inflight:
                    break
            if not ev:
                break
            self._kernel32.WaitForSingleObject(ev, 100)

    def write(self, pcm: bytes, *, expected_generation: int | None = None) -> bool:
        if not pcm:
            return True
        if len(pcm) % (SAMPLE_WIDTH * self.channels):
            pcm = pcm[: len(pcm) - (len(pcm) % (SAMPLE_WIDTH * self.channels))]
            if not pcm:
                return True
        with self._lock:
            if expected_generation is not None and expected_generation != self._generation:
                return False
            if self._hwo is None:
                self.start_locked()
            self._reap_done_locked()
            buf = ctypes.create_string_buffer(pcm, len(pcm))
            hdr = WAVEHDR(ctypes.addressof(buf), len(pcm), 0, 0, 0, 0, 0, 0)
            res = self._winmm.waveOutPrepareHeader(self._hwo, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR))
            if res != 0:
                return False
            res = self._winmm.waveOutWrite(self._hwo, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR))
            if res != 0:
                self._winmm.waveOutUnprepareHeader(self._hwo, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR))
                return False
            self._inflight.append((hdr, buf))
            return True

    def start_locked(self) -> None:
        if self._hwo is not None:
            return
        if self._winmm.waveOutGetNumDevs() == 0:
            raise RuntimeError("no Windows audio output device available")
        ev = self._kernel32.CreateEventW(None, False, False, None)
        if not ev:
            raise OSError("CreateEventW failed for waveOut")
        hwo = wintypes.HANDLE()
        fmt = _pcm_format(self.rate, self.channels)
        res = self._winmm.waveOutOpen(
            ctypes.byref(hwo),
            WAVE_MAPPER,
            ctypes.byref(fmt),
            ctypes.c_size_t(ev),
            0,
            CALLBACK_EVENT,
        )
        if res != 0:
            self._kernel32.CloseHandle(ev)
            raise OSError(f"waveOutOpen failed with MMSYSERR {res}")
        self._hwo = hwo
        self._event = ev
        self._stop_flag = False
        self._reaper = threading.Thread(target=self._reap_loop, name="blueair-waveout", daemon=True)
        self._reaper.start()

    def barge_in(self) -> None:
        """Immediately halt playback via waveOutReset() and drop queued headers."""
        with self._lock:
            self._generation += 1
            if self._hwo is not None:
                self._winmm.waveOutReset(self._hwo)
                self._reap_done_locked()
            if self._event is not None:
                self._kernel32.SetEvent(self._event)

    def stop(self) -> None:
        self.barge_in()

    def close(self) -> None:
        reaper: threading.Thread | None = None
        with self._lock:
            self._generation += 1
            self._stop_flag = True
            if self._hwo is not None:
                self._winmm.waveOutReset(self._hwo)
                self._reap_done_locked()
            if self._event is not None:
                self._kernel32.SetEvent(self._event)
            reaper = self._reaper
            self._reaper = None
        if reaper is not None and reaper.is_alive() and reaper is not threading.current_thread():
            reaper.join(timeout=1.0)
        with self._lock:
            if self._hwo is not None:
                self._reap_done_locked()
                self._winmm.waveOutClose(self._hwo)
                self._hwo = None
            if self._event is not None:
                self._kernel32.CloseHandle(self._event)
                self._event = None


class WinMMWaveIn:
    """24 kHz mono PCM16 microphone capture via Win32 winmm.dll for Push-to-Talk."""

    backend_name = "winmm"

    def __init__(
        self,
        rate: int = SAMPLE_RATE,
        channels: int = CHANNELS,
        chunk_ms: int = 30,
        num_buffers: int = 6,
    ) -> None:
        winmm, kernel32 = _load_win32_audio_libs()
        if winmm is None or kernel32 is None:
            raise RuntimeError("winmm.dll is only available on Windows")
        self._winmm = winmm
        self._kernel32 = kernel32
        self.rate = rate
        self.channels = channels
        self.chunk_bytes = (rate * chunk_ms // 1000) * channels * SAMPLE_WIDTH
        self.num_buffers = max(2, num_buffers)
        self._lock = threading.Lock()
        self._hwi: wintypes.HANDLE | None = None
        self._event: wintypes.HANDLE | None = None
        self._capturing = False
        self._buffers: list[tuple[WAVEHDR, ctypes.Array[ctypes.c_char]]] = []
        self._recorded = bytearray()
        self._on_chunk: Callable[[bytes], None] | None = None
        self._thread: threading.Thread | None = None

    @property
    def is_capturing(self) -> bool:
        with self._lock:
            return self._capturing

    def start(self, on_chunk: Callable[[bytes], None] | None = None) -> None:
        with self._lock:
            if self._capturing:
                return
            if self._winmm.waveInGetNumDevs() == 0:
                raise RuntimeError("no Windows audio input device available")
            ev = self._kernel32.CreateEventW(None, False, False, None)
            if not ev:
                raise OSError("CreateEventW failed for waveIn")
            hwi = wintypes.HANDLE()
            fmt = _pcm_format(self.rate, self.channels)
            res = self._winmm.waveInOpen(
                ctypes.byref(hwi),
                WAVE_MAPPER,
                ctypes.byref(fmt),
                ctypes.c_size_t(ev),
                0,
                CALLBACK_EVENT,
            )
            if res != 0:
                self._kernel32.CloseHandle(ev)
                raise OSError(f"waveInOpen failed with MMSYSERR {res}")
            self._hwi = hwi
            self._event = ev
            self._on_chunk = on_chunk
            self._recorded.clear()
            self._buffers.clear()
            try:
                for _ in range(self.num_buffers):
                    buf = ctypes.create_string_buffer(self.chunk_bytes)
                    hdr = WAVEHDR(ctypes.addressof(buf), self.chunk_bytes, 0, 0, 0, 0, 0, 0)
                    r1 = self._winmm.waveInPrepareHeader(hwi, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR))
                    if r1 != 0:
                        raise OSError(f"waveInPrepareHeader failed: {r1}")
                    r2 = self._winmm.waveInAddBuffer(hwi, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR))
                    if r2 != 0:
                        self._winmm.waveInUnprepareHeader(hwi, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR))
                        raise OSError(f"waveInAddBuffer failed: {r2}")
                    self._buffers.append((hdr, buf))
                r3 = self._winmm.waveInStart(hwi)
                if r3 != 0:
                    raise OSError(f"waveInStart failed: {r3}")
            except Exception:
                self._cleanup_locked()
                raise
            self._capturing = True
            self._thread = threading.Thread(target=self._capture_loop, name="blueair-wavein", daemon=True)
            self._thread.start()

    def _capture_loop(self) -> None:
        while True:
            pending_chunks: list[bytes] = []
            with self._lock:
                capturing = self._capturing
                ev = self._event
                hwi = self._hwi
                on_chunk = self._on_chunk
                if hwi is None:
                    break
                for hdr, _buf in self._buffers:
                    if hdr.dwFlags & WHDR_DONE:
                        n = int(hdr.dwBytesRecorded)
                        if n > 0:
                            chunk = ctypes.string_at(hdr.lpData, n)
                            self._recorded.extend(chunk)
                            if on_chunk is not None:
                                pending_chunks.append(chunk)
                        if capturing:
                            hdr.dwBytesRecorded = 0
                            hdr.dwFlags &= ~WHDR_DONE
                            self._winmm.waveInAddBuffer(hwi, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR))
            if on_chunk is not None:
                for chunk in pending_chunks:
                    try:
                        on_chunk(chunk)
                    except Exception:
                        pass
            if not capturing:
                break
            if ev:
                self._kernel32.WaitForSingleObject(ev, 50)

    def _cleanup_locked(self) -> None:
        if self._hwi is not None:
            self._winmm.waveInStop(self._hwi)
            self._winmm.waveInReset(self._hwi)
            for hdr, _buf in self._buffers:
                if hdr.dwFlags & WHDR_PREPARED:
                    self._winmm.waveInUnprepareHeader(self._hwi, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR))
            self._buffers.clear()
            self._winmm.waveInClose(self._hwi)
            self._hwi = None
        if self._event is not None:
            self._kernel32.CloseHandle(self._event)
            self._event = None

    def stop(self) -> bytes:
        thread: threading.Thread | None = None
        with self._lock:
            if not self._capturing and self._hwi is None:
                return bytes(self._recorded)
            self._capturing = False
            if self._hwi is not None:
                self._winmm.waveInStop(self._hwi)
                self._winmm.waveInReset(self._hwi)
            if self._event is not None:
                self._kernel32.SetEvent(self._event)
            thread = self._thread
            self._thread = None
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        with self._lock:
            self._cleanup_locked()
            return bytes(self._recorded)

    def close(self) -> None:
        self.stop()


class SoundDeviceOutput:
    """Optional sounddevice playback backend (used only if installed & requested)."""

    backend_name = "sounddevice"

    def __init__(self, rate: int = SAMPLE_RATE, channels: int = CHANNELS) -> None:
        import sounddevice as sd

        self._sd = sd
        self.rate = rate
        self.channels = channels
        self._lock = threading.Lock()
        self._stream = None
        self._generation = 0
        self._playing = False

    @property
    def is_playing(self) -> bool:
        with self._lock:
            return self._playing

    def start(self) -> None:
        with self._lock:
            if self._stream is None:
                self._stream = self._sd.RawOutputStream(samplerate=self.rate, channels=self.channels, dtype="int16")
                self._stream.start()

    def write(self, pcm: bytes, *, expected_generation: int | None = None) -> bool:
        if not pcm:
            return True
        with self._lock:
            if expected_generation is not None and expected_generation != self._generation:
                return False
            if self._stream is None:
                self._stream = self._sd.RawOutputStream(samplerate=self.rate, channels=self.channels, dtype="int16")
                self._stream.start()
            self._playing = True
            stream = self._stream
        stream.write(pcm)
        with self._lock:
            self._playing = False
        return True

    def barge_in(self) -> None:
        with self._lock:
            self._generation += 1
            self._playing = False
            if self._stream is not None:
                try:
                    self._stream.abort()
                except Exception:
                    pass
                try:
                    self._stream.close()
                except Exception:
                    pass
                self._stream = None

    def stop(self) -> None:
        self.barge_in()

    def close(self) -> None:
        self.barge_in()


class SoundDeviceInput:
    """Optional sounddevice capture backend (used only if installed & requested)."""

    backend_name = "sounddevice"

    def __init__(self, rate: int = SAMPLE_RATE, channels: int = CHANNELS) -> None:
        import sounddevice as sd

        self._sd = sd
        self.rate = rate
        self.channels = channels
        self._lock = threading.Lock()
        self._stream = None
        self._capturing = False
        self._recorded = bytearray()
        self._on_chunk: Callable[[bytes], None] | None = None

    @property
    def is_capturing(self) -> bool:
        with self._lock:
            return self._capturing

    def start(self, on_chunk: Callable[[bytes], None] | None = None) -> None:
        with self._lock:
            if self._capturing:
                return
            self._recorded.clear()
            self._on_chunk = on_chunk
            blocksize = self.rate * 30 // 1000

            def cb(indata, _frames, _time, _status):
                chunk = bytes(indata)
                with self._lock:
                    if not self._capturing:
                        return
                    self._recorded.extend(chunk)
                    fn = self._on_chunk
                if fn is not None:
                    try:
                        fn(chunk)
                    except Exception:
                        pass

            self._stream = self._sd.RawInputStream(
                samplerate=self.rate, channels=self.channels, dtype="int16", blocksize=blocksize, callback=cb
            )
            self._capturing = True
            self._stream.start()

    def stop(self) -> bytes:
        with self._lock:
            self._capturing = False
            stream, self._stream = self._stream, None
            data = bytes(self._recorded)
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        return data

    def close(self) -> None:
        self.stop()


class MockAudioOutput:
    """Safe headless/mock PCM16 output fallback for tests & systems without audio hardware."""

    backend_name = "mock"

    def __init__(self, rate: int = SAMPLE_RATE, channels: int = CHANNELS) -> None:
        self.rate = rate
        self.channels = channels
        self._lock = threading.Lock()
        self.chunks: list[bytes] = []
        self.barge_in_count = 0
        self.generation = 0
        self._playing = False

    @property
    def is_playing(self) -> bool:
        with self._lock:
            return self._playing

    @property
    def played_bytes(self) -> bytes:
        with self._lock:
            return b"".join(self.chunks)

    def start(self) -> None:
        pass

    def write(self, pcm: bytes, *, expected_generation: int | None = None) -> bool:
        if not pcm:
            return True
        with self._lock:
            if expected_generation is not None and expected_generation != self.generation:
                return False
            self._playing = True
            self.chunks.append(bytes(pcm))
            return True

    def barge_in(self) -> None:
        with self._lock:
            self.generation += 1
            self.barge_in_count += 1
            self._playing = False

    def stop(self) -> None:
        self.barge_in()

    def close(self) -> None:
        self.barge_in()


class MockAudioInput:
    """Safe headless/mock PCM16 mic capture fallback for tests & systems without mic hardware."""

    backend_name = "mock"

    def __init__(self, rate: int = SAMPLE_RATE, channels: int = CHANNELS) -> None:
        self.rate = rate
        self.channels = channels
        self._lock = threading.Lock()
        self._capturing = False
        self._recorded = bytearray()
        self._on_chunk: Callable[[bytes], None] | None = None

    @property
    def is_capturing(self) -> bool:
        with self._lock:
            return self._capturing

    def start(self, on_chunk: Callable[[bytes], None] | None = None) -> None:
        with self._lock:
            self._capturing = True
            self._recorded.clear()
            self._on_chunk = on_chunk

    def feed_mock_pcm(self, pcm: bytes) -> None:
        with self._lock:
            if not self._capturing:
                return
            self._recorded.extend(pcm)
            cb = self._on_chunk
        if cb is not None:
            cb(pcm)

    def stop(self) -> bytes:
        with self._lock:
            self._capturing = False
            return bytes(self._recorded)

    def close(self) -> None:
        self.stop()


def create_audio_output(*, prefer: str = "auto", mock: bool = False) -> AudioOutput:
    """Return a working AudioOutput (WinMM on Windows, optional sounddevice, or MockAudioOutput)."""
    if mock or prefer == "mock":
        return MockAudioOutput()
    if prefer in ("auto", "winmm") and sys.platform == "win32" and has_winmm_output_device():
        try:
            out = WinMMWaveOut()
            out.start()
            return out
        except Exception:
            pass
    if prefer in ("auto", "sounddevice"):
        try:
            import sounddevice as _sd  # noqa: F401

            out_sd = SoundDeviceOutput()
            out_sd.start()
            return out_sd
        except Exception:
            pass
    return MockAudioOutput()


def create_audio_input(*, prefer: str = "auto", mock: bool = False) -> AudioInput:
    """Return a working AudioInput (WinMM on Windows, optional sounddevice, or MockAudioInput)."""
    if mock or prefer == "mock":
        return MockAudioInput()
    if prefer in ("auto", "winmm") and sys.platform == "win32" and has_winmm_input_device():
        try:
            if winmm_available():
                return WinMMWaveIn()
        except Exception:
            pass
    if prefer in ("auto", "sounddevice"):
        try:
            import sounddevice as _sd  # noqa: F401

            return SoundDeviceInput()
        except Exception:
            pass
    return MockAudioInput()
