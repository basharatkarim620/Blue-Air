"""Headless unit tests for Blue Air Windows Overlay UI, QR, hotkeys, audio I/O & settings."""

from __future__ import annotations

from pathlib import Path
import time

import pytest

from blueair.windows_ui.audio_io import (
    CHANNELS,
    SAMPLE_RATE,
    SAMPLE_WIDTH,
    MockAudioInput,
    MockAudioOutput,
    create_audio_input,
    create_audio_output,
)
from blueair.windows_ui.hotkeys import (
    VK_CONTROL,
    VK_ESCAPE,
    VK_LCONTROL,
    VK_SPACE,
    HotkeyManager,
    parse_hotkey,
)
from blueair.windows_ui.overlay import OverlayController
from blueair.windows_ui.qr import encode_qr, render_ascii, render_tk_canvas
from blueair.windows_ui.settings import (
    SettingsState,
    elevenlabs_key_status,
    get_indian_voice_presets,
    load_settings_state,
    save_settings_to_config,
    validate_language,
    validate_relay_url,
)

ROOT = Path(__file__).resolve().parent.parent


class _FakeCanvas:
    def __init__(self, width: int = 200, height: int = 200) -> None:
        self._width = width
        self._height = height
        self.configured: dict = {}
        self.rects: list[tuple[tuple[float, float, float, float], str]] = []
        self.deleted: list[str] = []

    def winfo_width(self) -> int:
        return self._width

    def winfo_height(self) -> int:
        return self._height

    def configure(self, **kw) -> None:
        self.configured.update(kw)

    def delete(self, tag: str) -> None:
        self.deleted.append(tag)
        if tag == "all":
            self.rects.clear()

    def create_rectangle(self, x0: float, y0: float, x1: float, y1: float, *, fill: str = "", **_kw) -> int:
        self.rects.append(((x0, y0, x1, y1), fill))
        return len(self.rects)


def test_overlay_drive_consent_gate_required_and_resets_on_exit() -> None:
    mode_events: list[tuple[str, bool]] = []
    ctrl = OverlayController(on_mode_change=lambda mode, consent: mode_events.append((mode, consent)))

    assert ctrl.mode == "dry-run"
    assert ctrl.drive_consent is False

    # Direct switch to Drive must block until explicit user consent.
    assert ctrl.request_mode_switch("drive") == "consent_required"
    assert ctrl.pending_drive_consent is True
    assert ctrl.drive_consent is False
    assert ctrl.mode == "dry-run"
    assert mode_events == []

    # Declining keeps the session safe.
    ctrl.decline_drive_consent()
    assert ctrl.pending_drive_consent is False
    assert ctrl.drive_consent is False
    assert ctrl.mode == "dry-run"

    # Approving unlocks Drive mode cleanly.
    assert ctrl.request_mode_switch("drive") == "consent_required"
    ctrl.approve_drive_consent()
    assert ctrl.pending_drive_consent is False
    assert ctrl.drive_consent is True
    assert ctrl.mode == "drive"
    assert mode_events[-1] == ("drive", True)

    # Leaving Drive clears consent so re-entry prompts again.
    assert ctrl.request_mode_switch("guide") == "switched"
    assert ctrl.mode == "guide"
    assert ctrl.drive_consent is False
    assert ctrl.request_mode_switch("drive") == "consent_required"


def test_overlay_confirm_request_never_auto_approves_and_denies_on_supersede_or_expiry() -> None:
    replies: list[tuple[str, bool]] = []
    ctrl = OverlayController(on_confirm_reply=lambda cid, ok: replies.append((cid, ok)))

    p1 = ctrl.on_confirm_request("conf-1", "Format drive D?", countdown_s=10.0, now=100.0)
    assert ctrl.pending_confirm is p1
    assert replies == []

    # Wrong confirm_id cannot approve an active prompt.
    assert ctrl.respond_confirm(True, confirm_id="wrong-id") is False
    assert ctrl.pending_confirm is p1
    assert replies == []

    # Superseding confirmation automatically denies the earlier prompt.
    p2 = ctrl.on_confirm_request("conf-2", "Delete file?", countdown_s=5.0, now=102.0)
    assert replies == [("conf-1", False)]
    assert ctrl.pending_confirm is p2

    # Expired confirmation auto-denies.
    assert ctrl.expire_confirm_if_needed(now=106.0) is False
    assert ctrl.expire_confirm_if_needed(now=107.1) is True
    assert replies == [("conf-1", False), ("conf-2", False)]
    assert ctrl.pending_confirm is None

    # Explicit user approval works for active confirm_id.
    ctrl.on_confirm_request("conf-3", "Click Submit", countdown_s=30.0, now=200.0)
    assert ctrl.respond_confirm(True, confirm_id="conf-3") is True
    assert replies[-1] == ("conf-3", True)


def test_overlay_cross_device_routing_checks_linked_device_and_language() -> None:
    local_msgs: list[str] = []
    phone_msgs: list[str] = []
    ctrl = OverlayController(
        on_send_text=local_msgs.append,
        on_send_phone_command=phone_msgs.append,
    )

    unlinked = ctrl.submit_text("Phone pe WhatsApp kholo")
    assert unlinked["status"] == "unlinked"
    assert unlinked["target"] == "phone"
    assert phone_msgs == []

    ctrl.set_linked_device("Pixel 9")
    assert "Pixel 9" in ctrl.status_text()

    routed = ctrl.submit_text("Phone pe WhatsApp kholo")
    assert routed["status"] == "routed_phone"
    assert routed["target"] == "phone"
    assert len(phone_msgs) == 1

    local_hi = ctrl.submit_text("PC pe Notepad kholo")
    assert local_hi["status"] == "local"
    assert local_hi["target"] == "pc"
    assert len(local_msgs) == 1


def _assert_finder_pattern(matrix: tuple[tuple[bool, ...], ...], top: int, left: int) -> None:
    for r in range(7):
        for c in range(7):
            val = matrix[top + r][left + c]
            if r in (0, 6) or c in (0, 6):
                assert val is True, f"outer finder ring mismatch at ({top + r}, {left + c})"
            elif r in (1, 5) or c in (1, 5):
                assert val is False, f"inner finder separator mismatch at ({top + r}, {left + c})"
            else:
                assert val is True, f"center finder block mismatch at ({top + r}, {left + c})"


def test_pure_python_qr_matrix_structure_and_canvas_render() -> None:
    state = SettingsState(
        link_host="192.168.1.42",
        link_port=8766,
        link_pin="123456",
        link_device_id="win-desktop-01",
        link_device_name="Workstation",
    )
    uri = state.pairing_uri()
    assert uri.startswith("blueair://pair?")
    assert "192.168.1.42" in uri
    assert "8766" in uri
    assert "pin=123456" in uri

    qr = encode_qr(uri, ecc="L")
    assert 1 <= qr.version <= 15
    assert qr.size == 17 + 4 * qr.version
    assert len(qr.matrix) == qr.size
    assert all(len(row) == qr.size for row in qr.matrix)

    # All 3 corner finder patterns and dark module must obey QR ISO 18004 structure.
    _assert_finder_pattern(qr.matrix, 0, 0)
    _assert_finder_pattern(qr.matrix, 0, qr.size - 7)
    _assert_finder_pattern(qr.matrix, qr.size - 7, 0)
    assert qr.matrix[4 * qr.version + 9][8] is True

    # Timing patterns on row 6 and column 6 alternate black/white between separators.
    for idx in range(8, qr.size - 8):
        expected = idx % 2 == 0
        assert qr.matrix[6][idx] is expected
        assert qr.matrix[idx][6] is expected

    # Full JSON qr_payload() (~200+ bytes -> V7+) must also encode cleanly with valid finders/timing.
    json_qr = encode_qr(state.qr_payload(), ecc="L")
    assert 7 <= json_qr.version <= 15
    assert json_qr.size == 17 + 4 * json_qr.version
    _assert_finder_pattern(json_qr.matrix, 0, 0)
    _assert_finder_pattern(json_qr.matrix, 0, json_qr.size - 7)
    _assert_finder_pattern(json_qr.matrix, json_qr.size - 7, 0)
    assert json_qr.matrix[4 * json_qr.version + 9][8] is True

    ascii_art = render_ascii(qr, border=2)
    lines = ascii_art.splitlines()
    # Half-block rendering packs 2 vertical modules per character line.
    assert len(lines) == (qr.size + 4 + 1) // 2
    assert len(lines[0]) == qr.size + 4

    canvas = _FakeCanvas(220, 220)
    render_tk_canvas(canvas, uri, pixel_size=220, quiet_zone=2)
    assert canvas.deleted == ["all"]
    dark_count = sum(1 for row in qr.matrix for cell in row if cell)
    # 1 background rectangle + 1 rectangle per dark module
    assert len(canvas.rects) == 1 + dark_count


def test_hotkeys_and_double_esc_kill_switch_trigger_stop_barge_in_and_link_stop() -> None:
    events: list[str] = []
    released: list[int] = []
    audio_out = MockAudioOutput()
    assert isinstance(create_audio_output(mock=True), MockAudioOutput)
    assert isinstance(create_audio_input(mock=True), MockAudioInput)
    assert (SAMPLE_RATE, CHANNELS, SAMPLE_WIDTH) == (24000, 1, 2)

    ctrl = OverlayController(on_stop_all=lambda reason: events.append(f"ctrl_stop:{reason}"))
    ctrl.on_confirm_request("conf-kill", "Dangerous write", countdown_s=30.0)

    def _barge_in() -> None:
        audio_out.barge_in()
        events.append("barge_in")

    mgr = HotkeyManager(
        ptt_hotkey="Ctrl+Space",
        esc_window_s=1.0,
        on_ptt_start=lambda: (ctrl.start_ptt(), events.append("ptt_start")),
        on_ptt_stop=lambda: (ctrl.stop_ptt(), events.append("ptt_stop")),
        on_kill=lambda reason: (events.append(f"kill:{reason}"), ctrl.stop_all(reason)),
        on_cancel_task=lambda: events.append("cancel_task"),
        on_barge_in=_barge_in,
        on_link_stop=lambda: events.append("link_stop"),
        release_modifiers=lambda: released.append(1),
    )

    assert parse_hotkey("Ctrl+Alt+Space").vk_code == VK_SPACE

    # Tagged synthetic input must never trigger user hotkeys.
    assert mgr.process_key_event(VK_LCONTROL, True, now=1.0, tagged=True) is None
    assert mgr.process_key_event(VK_SPACE, True, now=1.0, tagged=True) is None
    assert ctrl.ptt_active is False

    # Genuine Ctrl+Space press/release controls PTT cleanly.
    assert mgr.process_key_event(VK_CONTROL, True, now=2.0) is None
    assert mgr.process_key_event(VK_SPACE, True, now=2.05) == "ptt_start"
    assert mgr.process_key_event(VK_SPACE, True, now=2.10) is None  # key-repeat ignored
    assert ctrl.ptt_active is True
    assert mgr.process_key_event(VK_SPACE, False, now=2.3) == "ptt_stop"
    assert ctrl.ptt_active is False

    # Start audio output before emergency stop.
    audio_out.start()
    gen0 = audio_out.generation
    assert audio_out.write(b"\x10\x20" * 160, expected_generation=gen0) is True
    assert len(audio_out.played_bytes) == 320
    assert audio_out.played_bytes == b"\x10\x20" * 160

    # Single Esc or widely spaced Esc presses must not kill.
    assert mgr.process_key_event(VK_ESCAPE, True, now=10.0) is None
    assert mgr.process_key_event(VK_ESCAPE, False, now=10.05) is None
    assert mgr.process_key_event(VK_ESCAPE, True, now=11.5) is None

    # Second Esc within 1.0s triggers full kill-switch chain.
    assert mgr.process_key_event(VK_ESCAPE, True, now=12.1) == "kill"
    assert "cancel_task" in events
    assert "barge_in" in events
    assert "link_stop" in events
    assert any(e.startswith("kill:") for e in events)
    assert any(e.startswith("ctrl_stop:") for e in events)
    assert released == [1]
    assert audio_out.barge_in_count == 1
    assert audio_out.write(b"\x01\x02" * 40, expected_generation=gen0) is False
    assert ctrl.status == "Paused"
    assert ctrl.pending_confirm is None


def test_audio_input_and_output_mock_contracts() -> None:
    mic = MockAudioInput()
    chunks: list[bytes] = []
    mic.start(on_chunk=chunks.append)
    assert mic.is_capturing is True
    mic.feed_mock_pcm(b"\x01\x02\x03\x04")
    mic.feed_mock_pcm(b"\x05\x06")
    recorded = mic.stop()
    assert recorded == b"\x01\x02\x03\x04\x05\x06"
    assert chunks == [b"\x01\x02\x03\x04", b"\x05\x06"]
    assert mic.is_capturing is False
    mic.close()


def test_settings_persistence_never_leaks_api_keys_and_validates_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret_val = "sk_live_blueair_super_secret_987654321"
    monkeypatch.setenv("ELEVENLABS_API_KEY", secret_val)

    present, status = elevenlabs_key_status()
    assert present is True
    assert "ELEVENLABS_API_KEY" in status
    assert secret_val not in status

    presets = get_indian_voice_presets()
    assert len(presets) >= 4
    assert all(p["voice_id"] for p in presets)

    assert validate_language("auto") == ""
    assert validate_language("hi") == "hi"
    assert validate_language("hinglish") == "hinglish"
    assert validate_language("hi-Latn") == "hinglish"
    assert validate_language("en") == "en"

    assert validate_relay_url("") == ""
    assert validate_relay_url("wss://relay.blueair.example/link") == "wss://relay.blueair.example/link"
    with pytest.raises(ValueError):
        validate_relay_url("ws://insecure.example/link")
    with pytest.raises(ValueError):
        validate_relay_url("wss://user:pass@example.com/link")

    cfg_file = tmp_path / "config.toml"
    # Pre-seed an unsafe config file containing secret-like keys; save must scrub them.
    cfg_file.write_text(
        f'elevenlabs_api_key = "{secret_val}"\nsecret_token = "abc"\n',
        encoding="utf-8",
    )

    state = SettingsState(
        stt_language="hinglish",
        ptt_hotkey="Ctrl+Shift+Space",
        tts_enabled=True,
        tts_voice_id="arjun",
        tts_model_id="eleven_flash_v2_5",
        provider="openrouter:anthropic/claude-haiku-5.5",
        decider="openai:gpt-6-luna",
        stt="openai:gpt-4o-mini-transcribe",
        confirmations=True,
        link_enabled=True,
        link_relay_url="wss://relay.blueair.example/v1",
        link_clipboard_sync=True,
        link_device_id="win-test-node",
    )
    saved_path = save_settings_to_config(state, cfg_file)
    written_text = saved_path.read_text(encoding="utf-8")

    assert secret_val not in written_text
    assert "elevenlabs_api_key" not in written_text.lower()
    assert "secret_token" not in written_text.lower()
    assert 'stt_language = "hinglish"' in written_text
    assert 'tts_voice_id = "arjun"' in written_text

    reloaded = load_settings_state(cfg_file)
    assert reloaded.stt_language == "hinglish"
    assert reloaded.tts_voice_id == "arjun"
    assert reloaded.tts_model_id == "eleven_flash_v2_5"
    assert reloaded.ptt_hotkey == "Ctrl+Shift+Space"
    assert reloaded.link_device_id == "win-test-node"
    assert reloaded.link_relay_url == "wss://relay.blueair.example/v1"


def test_start_blueair_bat_present_uses_crlf_and_launches_ui() -> None:
    bat_path = ROOT / "start_blueair.bat"
    assert bat_path.is_file()
    raw = bat_path.read_bytes()
    assert b"\r\n" in raw, "Windows .bat launcher must use CRLF line endings"
    bare_lf = raw.replace(b"\r\n", b"")
    assert b"\n" not in bare_lf, "start_blueair.bat contains bare LF line endings"
    text = raw.decode("utf-8")
    assert "-m blueair.cli ui" in text
    assert ".venv" in text
