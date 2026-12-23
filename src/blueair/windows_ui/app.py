"""Windows desktop entry point: embedded loopback brain Hub, Blue Air Link, Audio I/O, Hotkeys & Overlay."""

from __future__ import annotations

import argparse
import asyncio
from contextlib import suppress
import hmac
import inspect
import json
import logging
import os
from pathlib import Path
import queue
import secrets
import sys
import threading
import time
from typing import Any, Callable

from ..commands import GUIDE_VERBS, parse_line
from ..config import Config, load_config
from ..safety.killswitch import KillSwitch
from ..server import Hub, OWNER_APP_ROLE, OWNER_BRAIN_ROLE, owner_proof, ws_logger
from .audio_io import (
    AudioInput,
    AudioOutput,
    create_audio_input,
    create_audio_output,
)
from .hotkeys import HotkeyManager
from .overlay import OverlayController, OverlayWindow
from .settings import (
    SettingsState,
    SettingsWindow,
    detect_lan_ip,
    load_settings_state,
)

DEFAULT_BRAIN_HOST = "0.0.0.0"
DEFAULT_BRAIN_PORT = 8765
DEFAULT_LINK_PORT = 8766
log = logging.getLogger("blueair.windows_ui")


def _pack_media_frame(kind: int, ts: float, seq: int, payload: bytes) -> bytes:
    import struct

    return struct.pack(">BdI", kind, ts, seq) + payload


class _EmbeddedSessionBridge:
    """Loopback WebSocket client bridging the Windows Overlay UI to the embedded Hub."""

    def __init__(
        self,
        url: str,
        owner_token: str,
        ctrl: OverlayController,
        audio_out: AudioOutput,
        *,
        confirmations: bool = True,
        headless: bool = False,
        post_ui: Callable[[Callable[[], None]], None] | None = None,
        on_say: Callable[[str], None] | None = None,
    ) -> None:
        self.url = url
        self.owner_token = owner_token
        self.ctrl = ctrl
        self.audio_out = audio_out
        self.confirmations = confirmations
        self.headless = headless
        self._post_ui = post_ui or (lambda fn: fn())
        self._on_say = on_say or (lambda _text: None)
        self._ws = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event: asyncio.Event | None = None
        self._serial = 0
        self._media_seq = 0
        self._t0 = time.monotonic()
        self._session_id: str | None = None
        self._input_backend: Any = None
        self._capture_backend: Any = None
        self._capture_display: Any = None
        self._frames: dict[int, tuple[Any, float]] = {}

    async def reconnect_session(self) -> None:
        """Close current WS so run() immediately opens a fresh session with current mode/consent."""
        ws = self._ws
        if ws is not None:
            with suppress(Exception):
                await ws.close()

    def _now(self) -> float:
        return max(0.0, time.monotonic() - self._t0)

    def _ui(self, fn: Callable[[], None]) -> None:
        self._post_ui(fn)

    async def _send_event(self, kind: str, **data: Any) -> None:
        if self._ws is None:
            return
        self._serial += 1
        frame = json.dumps(
            {
                "type": kind,
                "id": f"win_{self._serial}",
                "session": self._session_id,
                "ts": self._now(),
                "data": data,
            }
        )
        with suppress(Exception):
            await self._ws.send(frame)

    async def send_text(self, text: str) -> None:
        await self._send_event("input.text.append", text=text)

    async def send_audio_chunk(self, pcm: bytes) -> None:
        if self._ws is None or not pcm:
            return
        self._media_seq += 1
        with suppress(Exception):
            await self._ws.send(_pack_media_frame(2, self._now(), self._media_seq, pcm))

    async def send_audio_end(self) -> None:
        await self._send_event("input.audio.end")

    async def send_confirm_reply(self, confirm_id: str, approved: bool) -> None:
        await self._send_event("confirm.reply", confirm_id=confirm_id, approved=approved)

    async def send_client_state(self, *, drive_consent: bool) -> None:
        await self._send_event(
            "client.state",
            held=[],
            frontmost_app=None,
            pointer={"x": 0.0, "y": 0.0},
            drive_consent=bool(drive_consent),
        )

    async def send_nack(self, scope: str = "escape") -> None:
        await self._send_event("computer.input.nack", scope=scope, cmd_ids=[], released=[])

    def _grab_jpeg_sync(self) -> tuple[bytes, Any, int, int]:
        from ..capture.backends import make_backend
        from ..capture.displays import pick_display
        from ..capture.gate import encode_jpeg

        if self._capture_display is None:
            self._capture_display = pick_display(0)
        if self._capture_backend is None:
            self._capture_backend = make_backend("auto")
        try:
            img = self._capture_backend.grab(self._capture_display, 1280)
        except Exception:
            self._capture_display = pick_display(0)
            self._capture_backend = make_backend("auto")
            img = self._capture_backend.grab(self._capture_display, 1280)
        jpeg = encode_jpeg(img, 70)
        return jpeg, self._capture_display, img.width, img.height

    async def _capture_once(self) -> None:
        if self.headless or self._ws is None:
            return
        try:
            jpeg, display, width, height = await asyncio.to_thread(self._grab_jpeg_sync)
            self._media_seq += 1
            seq = self._media_seq
            ts = self._now()
            self._frames[seq] = (display, ts)
            if len(self._frames) > 8:
                oldest = sorted(self._frames)[0]
                self._frames.pop(oldest, None)
            await self._ws.send(_pack_media_frame(1, ts, seq, jpeg))
            await self._send_event(
                "media.frame.meta",
                seq=seq,
                width=width,
                height=height,
                display=display.display_id,
                scale=display.scale,
                captured=ts,
            )
        except Exception:
            pass

    async def _execute_wire_commands(self, data: dict[str, Any]) -> None:
        cmds = data.get("cmds") or []
        results: list[dict[str, Any]] = []
        for item in cmds:
            cmd_id = str(item.get("cmd_id") or "")
            line = str(item.get("line") or "")
            wire_mode = str(item.get("mode") or self.ctrl.mode)
            seq = item.get("frame_seq") or item.get("seq")
            res = await self._run_single_command(cmd_id, line, wire_mode, seq)
            results.append(res)
        if results:
            await self._send_event("computer.command.results", results=results)

    async def _run_single_command(
        self,
        cmd_id: str,
        line: str,
        wire_mode: str,
        seq: int | None,
    ) -> dict[str, Any]:
        at = self._now()
        parsed = parse_line(line)
        if parsed is None or hasattr(parsed, "reason"):
            return {"cmd_id": cmd_id, "ok": False, "at": at, "error": "bad_command"}
        verb = parsed.verb
        if verb in ("say", "done", "note", "task", "wait"):
            return {"cmd_id": cmd_id, "ok": True, "at": at, "observed": {"via": "noop"}}
        if self.ctrl.mode == "guide" or wire_mode == "guide":
            if verb in GUIDE_VERBS:
                return {"cmd_id": cmd_id, "ok": True, "at": at, "observed": {"via": "overlay"}}
            return {"cmd_id": cmd_id, "ok": False, "at": at, "error": "guide_mode"}
        if self.ctrl.mode == "dry-run" or wire_mode == "dry-run":
            return {
                "cmd_id": cmd_id,
                "ok": True,
                "at": at,
                "observed": {"via": "dry-run", "planned": [line]},
            }
        if not self.ctrl.drive_consent:
            return {"cmd_id": cmd_id, "ok": False, "at": at, "error": "missing_drive_consent"}

        # Drive mode with explicit consent: run safely via WindowsBackend on Windows.
        try:
            if verb == "open":
                target = str(parsed.args.get("text") or "").strip()
                if not target:
                    return {"cmd_id": cmd_id, "ok": False, "at": self._now(), "error": "open_not_found"}
                if self.headless:
                    return {
                        "cmd_id": cmd_id,
                        "ok": True,
                        "at": self._now(),
                        "observed": {"via": "dry-run", "open": "app", "opened_app": target},
                    }
                opened_kind = await asyncio.to_thread(self._open_target_windows, target)
                return {
                    "cmd_id": cmd_id,
                    "ok": True,
                    "at": self._now(),
                    "observed": {"via": "hid-events", "open": opened_kind, "opened_app": target},
                }

            from ..act.events import HeldState, plan_events
            from ..act.mapping import Mapping

            if self._input_backend is None:
                if sys.platform == "win32" and not self.headless:
                    from ..act.windows import WindowsBackend

                    self._input_backend = WindowsBackend()
                else:
                    from ..act.quartz import DryRunBackend

                    self._input_backend = DryRunBackend()

            mapping = None
            if seq is not None and seq in self._frames:
                disp, _ = self._frames[seq]
                mapping = Mapping(
                    int(disp.width_pt),
                    int(disp.height_pt),
                    disp.x,
                    disp.y,
                    disp.width_pt,
                    disp.height_pt,
                    disp.display_id,
                )
            events = plan_events(parsed, mapping, HeldState())
            for ev in events:
                if ev.kind == "sleep":
                    await asyncio.sleep(ev.ms / 1000.0)
                else:
                    await asyncio.to_thread(self._input_backend.post, ev)
            via = "dry-run" if self.headless or sys.platform != "win32" else "hid-events"
            return {"cmd_id": cmd_id, "ok": True, "at": self._now(), "observed": {"via": via}}
        except Exception as exc:
            return {"cmd_id": cmd_id, "ok": False, "at": self._now(), "error": f"bad_command: {exc}"}

    @staticmethod
    def _open_target_windows(target: str) -> str:
        from ..open_links import SCHEME, link_error

        if SCHEME.match(target):
            if err := link_error(target):
                raise ValueError(err)
            import webbrowser

            webbrowser.open(target)
            return "draft" if target.lower().startswith("mailto:") else "url"

        import shutil
        import subprocess

        resolved = shutil.which(target) or shutil.which(f"{target}.exe")
        if resolved:
            subprocess.Popen([resolved])
            return "app"
        known_folders = {
            "downloads": Path.home() / "Downloads",
            "documents": Path.home() / "Documents",
            "desktop": Path.home() / "Desktop",
            "home": Path.home(),
        }
        folder = known_folders.get(target.lower())
        if folder and folder.exists():
            if sys.platform == "win32":
                os.startfile(str(folder))  # noqa: S606
            return "folder"
        if sys.platform == "win32":
            import ctypes

            rc = ctypes.windll.shell32.ShellExecuteW(None, "open", target, None, None, 1)
            if rc <= 32:
                raise ValueError("open_not_found")
            return "app"
        raise ValueError("open_not_found")

    async def run(self, stop_event: asyncio.Event) -> None:
        import websockets

        self._loop = asyncio.get_running_loop()
        self._stop_event = stop_event
        while not stop_event.is_set():
            try:
                async with websockets.connect(self.url, proxy=None, max_size=8 << 20) as ws:
                    self._ws = ws
                    nonce = secrets.token_hex(32)
                    proof = owner_proof(self.owner_token, OWNER_APP_ROLE, nonce)
                    expected_brain = owner_proof(self.owner_token, OWNER_BRAIN_ROLE, nonce)
                    await self._send_event(
                        "session.create",
                        client="blueair-windows-ui/0.3",
                        displays=[
                            {
                                "id": 1,
                                "width_pt": 1920,
                                "height_pt": 1080,
                                "scale": 1.0,
                                "origin": [0, 0],
                            }
                        ],
                        modes=["dry-run", "guide", "drive"],
                        mode=self.ctrl.mode,
                        input_backend="dry-run" if self.ctrl.mode != "drive" else "sendinput",
                        capabilities=["voice.out"],
                        drive_consent=self.ctrl.drive_consent,
                        confirmations=self.confirmations,
                        platform="windows",
                        owner_nonce=nonce,
                        owner_proof=proof,
                    )
                    async with asyncio.timeout(5.0):
                        created_raw = await ws.recv()
                    created = json.loads(created_raw)
                    cdata = created.get("data", {})
                    if not hmac.compare_digest(str(cdata.get("owner_proof") or ""), expected_brain):
                        await ws.close()
                        break
                    self._session_id = cdata.get("session")
                    await self._capture_once()

                    while not stop_event.is_set():
                        try:
                            async with asyncio.timeout(0.5):
                                msg = await ws.recv()
                        except TimeoutError:
                            continue
                        if isinstance(msg, bytes):
                            if len(msg) > 13 and msg[0] == 3:
                                self.audio_out.write(msg[13:])
                            continue
                        ev = json.loads(msg)
                        etype = ev.get("type")
                        edata = ev.get("data") or {}
                        if etype == "computer.label.updated":
                            lbl = str(edata.get("label") or "Listening")
                            self._ui(lambda l=lbl: self.ctrl.set_status(l))
                        elif etype == "say":
                            txt = str(edata.get("text") or "")
                            if txt:
                                self._ui(lambda t=txt: self.ctrl.append_transcript("agent", t))
                                self._on_say(txt)
                        elif etype == "error":
                            msg_txt = str(edata.get("message") or edata.get("code") or "Error")
                            self._ui(lambda m=msg_txt: self.ctrl.append_transcript("error", m))
                        elif etype == "confirm.request":
                            cid = str(edata.get("confirm_id") or "")
                            summary = str(edata.get("summary") or "")
                            countdown = float(edata.get("countdown_s") or 60.0)
                            cmd_id = edata.get("cmd_id")
                            self._ui(
                                lambda c=cid, s=summary, cd=countdown, k=cmd_id: self.ctrl.on_confirm_request(
                                    c, s, cd, k
                                )
                            )
                        elif etype == "computer.commands":
                            await self._capture_once()
                            await self._execute_wire_commands(edata)
            except asyncio.CancelledError:
                break
            except Exception:
                if stop_event.is_set():
                    break
                await asyncio.sleep(0.4)
            finally:
                self._ws = None


class BlueAirDesktopApp:
    """Coordinated runtime for Blue Air Windows Desktop (Hub + Link + Audio + Hotkeys + UI)."""

    def __init__(
        self,
        *,
        cfg: Config | None = None,
        settings: SettingsState | None = None,
        host: str = DEFAULT_BRAIN_HOST,
        port: int = DEFAULT_BRAIN_PORT,
        link_port: int | None = None,
        enable_link: bool = True,
        headless: bool = False,
        mock_audio: bool = False,
    ) -> None:
        self.cfg = cfg or load_config()
        self.settings = settings or load_settings_state()
        self.host = host
        self.port = port
        self.link_port = link_port if link_port is not None else self.settings.link_port
        self.enable_link = enable_link and self.settings.link_enabled
        self.headless = headless

        self._ui_queue: queue.Queue[Callable[[], None]] = queue.Queue()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event: asyncio.Event | None = None
        self._thread: threading.Thread | None = None
        self._started = threading.Event()
        self._owner_token = secrets.token_hex(32)
        self.bound_port: int = port
        self.bound_link_port: int | None = None

        self.audio_out: AudioOutput = create_audio_output(mock=mock_audio or headless)
        self.audio_in: AudioInput = create_audio_input(mock=mock_audio or headless)
        backend_name = type(self.audio_in).__name__
        log.info("Microphone backend: %s", backend_name)
        if backend_name == "MockAudioInput" and not (mock_audio or headless):
            log.warning("No microphone backend available; install the voice extra and check Windows microphone permissions")
        self.speech_ctrl: Any = self._init_speech_controller()
        self.link_server: Any = None
        self.mdns: Any = None

        self.ctrl = OverlayController(
            on_send_text=self._handle_send_text,
            on_send_phone_command=self._handle_send_phone_command,
            on_mode_change=self._handle_mode_change,
            on_confirm_reply=self._handle_confirm_reply,
            on_stop_all=self._handle_stop_all,
            on_ptt_start=self._handle_ptt_start,
            on_ptt_stop=self._handle_ptt_stop,
            on_clipboard_sync=self._handle_clipboard_sync,
        )

        self.hotkeys = HotkeyManager(
            ptt_hotkey=self.settings.ptt_hotkey,
            killswitch=KillSwitch(),
            on_ptt_start=lambda: self._post_ui(self.ctrl.start_ptt),
            on_ptt_stop=lambda: self._post_ui(self.ctrl.stop_ptt),
            on_cancel_task=lambda: self._schedule_async(self._send_nack("escape")),
            on_barge_in=self._barge_in_audio,
            on_link_stop=self._send_link_stop,
            on_kill=lambda reason: self._post_ui(lambda: self.ctrl.stop_all(reason)),
        )

        self.bridge: _EmbeddedSessionBridge | None = None
        self.window: OverlayWindow | None = None
        self.settings_window: SettingsWindow | None = None

    def _init_speech_controller(self):
        try:
            from ..audio import tts as tts_mod

            sc_cls = getattr(tts_mod, "SpeechController", None)
            if sc_cls is not None:
                ctrl = sc_cls.from_config(self.cfg) if hasattr(sc_cls, "from_config") else sc_cls()
                if hasattr(ctrl, "register_stop_hook"):
                    ctrl.register_stop_hook(self.audio_out.barge_in)
                return ctrl
        except Exception:
            pass
        return None

    def _post_ui(self, fn: Callable[[], None]) -> None:
        if self.headless:
            fn()
        else:
            self._ui_queue.put(fn)

    def _schedule_async(self, coro) -> None:
        if self._loop is not None and not self._loop.is_closed():
            asyncio.run_coroutine_threadsafe(coro, self._loop)
        else:
            coro.close()

    def _barge_in_audio(self) -> None:
        self.audio_out.barge_in()
        if self.speech_ctrl is not None and hasattr(self.speech_ctrl, "barge_in"):
            with suppress(Exception):
                self.speech_ctrl.barge_in()

    async def _send_nack(self, scope: str = "escape") -> None:
        if self.bridge is not None:
            await self.bridge.send_nack(scope)

    def _send_link_stop(self) -> None:
        if self.link_server is not None:
            for attr in ("broadcast_stop", "send_stop", "stop_all"):
                fn = getattr(self.link_server, attr, None)
                if callable(fn):
                    res = fn()
                    if inspect.isawaitable(res):
                        self._schedule_async(res)
                    break

    def _handle_send_text(self, text: str) -> None:
        if self.bridge is not None:
            self._schedule_async(self._capture_and_send(text))

    async def _capture_and_send(self, text: str) -> None:
        if self.bridge is not None:
            await self.bridge._capture_once()
            await self.bridge.send_text(text)

    def _handle_send_phone_command(self, text: str) -> None:
        if self.link_server is None:
            return
        for attr in ("send_command", "dispatch_command"):
            fn = getattr(self.link_server, attr, None)
            if callable(fn):
                res = fn(text)
                if inspect.isawaitable(res):
                    self._schedule_async(res)
                break

    def _handle_mode_change(self, _mode: str, drive_consent: bool) -> None:
        if self.bridge is not None:
            self._schedule_async(self._switch_bridge_mode(drive_consent))

    async def _switch_bridge_mode(self, drive_consent: bool) -> None:
        if self.bridge is not None:
            await self.bridge.send_client_state(drive_consent=drive_consent)
            await self.bridge.reconnect_session()

    def _handle_confirm_reply(self, confirm_id: str, approved: bool) -> None:
        if self.bridge is not None:
            self._schedule_async(self.bridge.send_confirm_reply(confirm_id, approved))

    def _handle_stop_all(self, reason: str) -> None:
        self._barge_in_audio()
        self._send_link_stop()
        if self.bridge is not None:
            self._schedule_async(self.bridge.send_nack("escape"))
        if self.hotkeys.release_modifiers:
            with suppress(Exception):
                self.hotkeys.release_modifiers()

    def _handle_ptt_start(self) -> None:
        self._barge_in_audio()
        try:
            self.audio_in.start(
                on_chunk=lambda pcm: self._schedule_async(self.bridge.send_audio_chunk(pcm)) if self.bridge else None
            )
        except Exception as exc:
            self.ctrl.append_transcript("error", f"Mic unavailable: {exc}")

    def _handle_ptt_stop(self) -> None:
        with suppress(Exception):
            self.audio_in.stop()
        if self.bridge is not None:
            self._schedule_async(self.bridge.send_audio_end())

    def _handle_clipboard_sync(self, text: str) -> bool:
        if self.link_server is None or not self.ctrl.linked_device:
            return False
        for attr in ("send_clipboard", "sync_clipboard", "broadcast_clipboard"):
            fn = getattr(self.link_server, attr, None)
            if callable(fn):
                res = fn(text)
                if inspect.isawaitable(res):
                    self._schedule_async(res)
                return True
        return False

    def _apply_settings(self, state: SettingsState) -> None:
        self.settings = state
        self.cfg.provider = state.provider
        self.cfg.decider = state.decider
        self.cfg.stt = state.stt
        self.cfg.stt_language = state.stt_language
        self.cfg.confirmations = state.confirmations
        if hasattr(self.cfg, "tts"):
            self.cfg.tts = "elevenlabs" if state.tts_enabled else "off"
        if hasattr(self.cfg, "tts_voice_id"):
            self.cfg.tts_voice_id = state.tts_voice_id
        if hasattr(self.cfg, "tts_model_id"):
            self.cfg.tts_model_id = state.tts_model_id
        if hasattr(self.cfg, "tts_local_playback"):
            self.cfg.tts_local_playback = state.tts_local_playback
        self.speech_ctrl = self._init_speech_controller()
        self.hotkeys.set_ptt_hotkey(state.ptt_hotkey)
        if self.bridge is not None:
            self.bridge.confirmations = state.confirmations
            self._schedule_async(self.bridge.reconnect_session())

    def _test_voice(self, state: SettingsState) -> None:
        sample = "Namaste! Blue Air voice ready hai."
        try:
            from ..audio import tts as tts_mod

            tts_cls = getattr(tts_mod, "ElevenLabsTTS", None)
            local_cls = getattr(tts_mod, "LocalFallbackTTS", None)
            sc_cls = getattr(tts_mod, "SpeechController", None)
            resolve_fn = getattr(tts_mod, "resolve_voice_id", None)
            if tts_cls is not None and sc_cls is not None:
                voice_id = (
                    resolve_fn(state.tts_voice_id, state.stt_language, sample)
                    if callable(resolve_fn)
                    else state.tts_voice_id
                )
                api_key = os.environ.get("ELEVENLABS_API_KEY") or os.environ.get("BLUEAIR_ELEVENLABS_API_KEY") or ""
                backend = tts_cls(
                    api_key=api_key,
                    voice_id=voice_id,
                    model_id=state.tts_model_id,
                )
                fallback = local_cls() if local_cls is not None else None
                test_ctrl = sc_cls(
                    provider=backend,
                    fallback_provider=fallback,
                    enabled=True,
                    voice_id=voice_id,
                )
                if hasattr(test_ctrl, "register_stop_hook"):
                    test_ctrl.register_stop_hook(self.audio_out.barge_in)
                self._schedule_async(
                    test_ctrl.speak(
                        sample,
                        local_sink=self.audio_out.write,
                        language=state.stt_language,
                        voice_id=voice_id,
                    )
                )
                status = (
                    "Playing ElevenLabs test phrase..."
                    if api_key
                    else "Playing offline local fallback test phrase..."
                )
                self.ctrl.append_transcript("system", status)
                return
        except Exception as exc:
            self.ctrl.append_transcript("error", f"Voice test failed: {exc}")

    def _open_settings(self, tab: int = 0) -> None:
        if self.window is None:
            return
        if self.settings_window is not None:
            try:
                self.settings_window.focus_tab(tab)
                return
            except Exception:
                self.settings_window = None
        self.settings_window = SettingsWindow(
            self.window.root,
            self.settings,
            initial_tab=tab,
            on_apply=self._apply_settings,
            on_test_voice=self._test_voice,
            on_rotate_pin=lambda st: st.rotate_pin(),
            on_close=lambda: setattr(self, "settings_window", None),
        )

    async def _start_link_services(self) -> Any:
        if not self.enable_link:
            return None
        try:
            from ..link import LinkServer, MDNSAdvertiser, PairingInfo

            pairing = PairingInfo(
                host=self.settings.link_host or detect_lan_ip(),
                port=self.link_port,
                pin=self.settings.link_pin,
                device_id=self.settings.link_device_id,
                device_name=self.settings.link_device_name,
                relay_url=self.settings.link_relay_url,
            )

            def on_paired(device_info: Any) -> None:
                name = (
                    device_info.get("device_name")
                    if isinstance(device_info, dict)
                    else getattr(device_info, "device_name", None)
                ) or "Android"
                self._post_ui(lambda n=str(name): self.ctrl.set_linked_device(n))
                if self.settings_window is not None:
                    self._post_ui(lambda n=str(name): self.settings_window.update_phone_status(n))

            def on_disconnected(_device: Any = None) -> None:
                self._post_ui(lambda: self.ctrl.set_linked_device(None))
                if self.settings_window is not None:
                    self._post_ui(lambda: self.settings_window.update_phone_status(None))

            def on_remote_command(cmd_or_msg: Any, _peer: Any = None) -> dict[str, Any]:
                if isinstance(cmd_or_msg, dict):
                    route_info = cmd_or_msg.get("route") or {}
                    cmd_text = str(route_info.get("command_text") or cmd_or_msg.get("text") or "").strip()
                    target = str(route_info.get("target") or "pc")
                else:
                    cmd_text = str(cmd_or_msg).strip()
                    target = "pc"
                if cmd_text:
                    self._post_ui(lambda t=cmd_text: self.ctrl.append_transcript("phone", f"Phone requested: {t}"))
                    self._handle_send_text(cmd_text)
                return {"ok": bool(cmd_text), "target": target, "command_text": cmd_text}

            def on_remote_clipboard(msg: Any, _peer: Any = None) -> None:
                clip_text = str(msg.get("text") or "") if isinstance(msg, dict) else str(msg)
                if not clip_text:
                    return

                def _apply_clip() -> None:
                    self.ctrl.clipboard_text = clip_text
                    if self.settings.link_clipboard_sync and self.window is not None:
                        with suppress(Exception):
                            self.window.root.clipboard_clear()
                            self.window.root.clipboard_append(clip_text)
                    self.ctrl.append_transcript("phone", f"Clipboard received from phone ({len(clip_text)} chars).")

                self._post_ui(_apply_clip)

            def on_remote_stop(*_args: Any) -> None:
                self._post_ui(lambda: self.ctrl.stop_all("Blue Air Link stop"))

            # Adapt cleanly to LinkServer signature.
            sig = inspect.signature(LinkServer)
            kwargs: dict[str, Any] = {}
            candidates = {
                "pairing": pairing,
                "pairing_info": pairing,
                "host": "0.0.0.0",
                "port": self.link_port,
                "pin": self.settings.link_pin,
                "device_id": self.settings.link_device_id,
                "device_name": self.settings.link_device_name,
                "platform": "windows",
                "relay_url": self.settings.link_relay_url,
                "enable_mdns": True,
                "on_paired": on_paired,
                "on_device_connected": on_paired,
                "on_disconnected": on_disconnected,
                "on_device_disconnected": on_disconnected,
                "on_command": on_remote_command,
                "on_clipboard": on_remote_clipboard,
                "on_stop": on_remote_stop,
            }
            for pname in sig.parameters:
                if pname in candidates:
                    kwargs[pname] = candidates[pname]
            server = LinkServer(**kwargs)
            self.link_server = server
            if hasattr(server, "start"):
                await server.start()
                self.bound_link_port = getattr(server, "bound_port", getattr(server, "port", self.link_port))
            if "enable_mdns" not in sig.parameters:
                with suppress(Exception):
                    mdns_params = inspect.signature(MDNSAdvertiser).parameters
                    if "pairing" in mdns_params:
                        self.mdns = MDNSAdvertiser(pairing=pairing)
                    else:
                        self.mdns = MDNSAdvertiser(
                            port=self.bound_link_port or self.link_port,
                            host=self.settings.link_host or detect_lan_ip(),
                            device_id=self.settings.link_device_id,
                            device_name=self.settings.link_device_name,
                        )
                    if hasattr(self.mdns, "start"):
                        res = self.mdns.start()
                        if inspect.isawaitable(res):
                            await res
            return server
        except Exception:
            return None

    async def _run_backend_loop(self) -> None:
        from websockets.asyncio.server import serve as ws_listen

        self._loop = asyncio.get_running_loop()
        self._stop_event = asyncio.Event()
        hub = Hub(self.cfg, owner_token=self._owner_token)

        async with ws_listen(
            hub.websocket,
            self.host,
            self.port,
            max_size=8 << 20,
            origins=[None],
            logger=ws_logger(),
        ) as ws_server:
            if ws_server.sockets:
                self.bound_port = ws_server.sockets[0].getsockname()[1]
            # Keep the desktop UI client local while allowing the paired phone to
            # reach the authenticated Brain Hub over the LAN.
            url = f"ws://127.0.0.1:{self.bound_port}/v1/session"
            self.bridge = _EmbeddedSessionBridge(
                url,
                self._owner_token,
                self.ctrl,
                self.audio_out,
                confirmations=self.settings.confirmations,
                headless=self.headless,
                post_ui=self._post_ui,
                on_say=lambda text: self.speech_ctrl.start_speaking(
                    text, local_sink=self.audio_out.write, language=self.settings.stt_language
                ) if self.speech_ctrl is not None else None,
            )
            await self._start_link_services()
            self._started.set()
            bridge_task = asyncio.create_task(self.bridge.run(self._stop_event))
            try:
                await self._stop_event.wait()
            finally:
                bridge_task.cancel()
                with suppress(asyncio.CancelledError):
                    await bridge_task
                if self.mdns is not None and hasattr(self.mdns, "stop"):
                    with suppress(Exception):
                        res = self.mdns.stop()
                        if inspect.isawaitable(res):
                            await res
                if self.link_server is not None and hasattr(self.link_server, "stop"):
                    with suppress(Exception):
                        res = self.link_server.stop()
                        if inspect.isawaitable(res):
                            await res
                await hub.cancel_control()

    def start_backend(self) -> None:
        self._started.clear()
        self._thread = threading.Thread(
            target=lambda: asyncio.run(self._run_backend_loop()),
            name="blueair-desktop-brain",
            daemon=True,
        )
        self._thread.start()
        self._started.wait(timeout=5.0)
        self.hotkeys.start(headless=self.headless)

    def shutdown(self) -> None:
        self.hotkeys.stop()
        self._barge_in_audio()
        with suppress(Exception):
            self.audio_in.close()
        with suppress(Exception):
            self.audio_out.close()
        if self._loop is not None and self._stop_event is not None and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._stop_event.set)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def run_ui(self, *, smoke_s: float | None = None) -> int:
        self.start_backend()
        if self.headless:
            try:
                time.sleep(smoke_s if smoke_s is not None else 0.2)
            finally:
                self.shutdown()
            return 0

        self.window = OverlayWindow(
            self.ctrl,
            on_open_settings=self._open_settings,
            on_quit=self.shutdown,
        )

        def poll_ui() -> None:
            while True:
                try:
                    fn = self._ui_queue.get_nowait()
                except queue.Empty:
                    break
                with suppress(Exception):
                    fn()
            self.ctrl.expire_confirm_if_needed()
            if self.window is not None:
                self.window.sync_from_controller()
                self.window.root.after(40, poll_ui)

        self.window.root.after(40, poll_ui)
        if smoke_s is not None:
            self.window.root.after(max(50, int(smoke_s * 1000)), self.window._handle_close)
        try:
            self.window.root.mainloop()
        finally:
            self.shutdown()
        return 0


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="blueair ui", description="Blue Air Windows Floating Overlay & Brain Hub")
    p.add_argument("--host", default=DEFAULT_BRAIN_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_BRAIN_PORT)
    p.add_argument("--link-port", type=int, default=DEFAULT_LINK_PORT)
    p.add_argument("--no-link", action="store_true", help="disable LAN Blue Air Link server")
    p.add_argument("--headless", action="store_true", help="run backend without opening Tk window")
    p.add_argument("--smoke-s", type=float, default=None, help="exit cleanly after N seconds")
    p.add_argument("--config", help="TOML config path")
    p.add_argument("--provider")
    p.add_argument("--decider")
    p.add_argument("--stt")
    p.add_argument("--stt-language")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    overrides = {
        "provider": args.provider,
        "decider": args.decider,
        "stt": args.stt,
        "stt_language": args.stt_language,
    }
    cfg = load_config(args.config, overrides)
    settings = load_settings_state(Path(args.config) if args.config else None)
    if args.provider:
        settings.provider = args.provider
    if args.decider:
        settings.decider = args.decider
    if args.stt:
        settings.stt = args.stt
    if args.stt_language is not None:
        settings.stt_language = args.stt_language

    app = BlueAirDesktopApp(
        cfg=cfg,
        settings=settings,
        host=args.host,
        port=args.port,
        link_port=args.link_port,
        enable_link=not args.no_link,
        headless=args.headless,
    )
    return app.run_ui(smoke_s=args.smoke_s)
