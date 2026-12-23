"""Windows desktop Floating Overlay, Audio I/O, Hotkeys, QR & Settings UI."""

from __future__ import annotations

from .app import BlueAirDesktopApp, main
from .audio_io import (
    CHANNELS,
    SAMPLE_RATE,
    SAMPLE_WIDTH,
    MockAudioInput,
    MockAudioOutput,
    create_audio_input,
    create_audio_output,
)
from .hotkeys import HotkeyManager, HotkeySpec, parse_hotkey
from .overlay import ConfirmPrompt, OverlayController, TranscriptEntry
from .qr import QRCode, encode_qr, render_ascii, render_tk_canvas
from .settings import SettingsState, load_settings_state, save_settings_to_config

__all__ = [
    "BlueAirDesktopApp",
    "CHANNELS",
    "ConfirmPrompt",
    "HotkeyManager",
    "HotkeySpec",
    "MockAudioInput",
    "MockAudioOutput",
    "OverlayController",
    "QRCode",
    "SAMPLE_RATE",
    "SAMPLE_WIDTH",
    "SettingsState",
    "TranscriptEntry",
    "create_audio_input",
    "create_audio_output",
    "encode_qr",
    "load_settings_state",
    "main",
    "parse_hotkey",
    "render_ascii",
    "render_tk_canvas",
    "save_settings_to_config",
]
