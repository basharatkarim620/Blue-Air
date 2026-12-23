"""Blue Air Windows Settings state, TOML persistence (never writing secrets), and 4-tab Tk UI."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import secrets
import socket
import tomllib
from typing import Any, Callable
from urllib.parse import urlencode, urlsplit

from .hotkeys import HOTKEY_PRESETS, parse_hotkey
from .qr import render_tk_canvas

# Palette matching Blue Air's obsidian & sky-blue aesthetic
BG_DARK = "#0B1020"
BG_SURFACE = "#131B2E"
BG_INPUT = "#1A243D"
BORDER_COLOR = "#263354"
ACCENT = "#38BDF8"
TEXT_PRIMARY = "#F8FAFC"
TEXT_MUTED = "#94A3B8"
SUCCESS = "#22C55E"
WARNING = "#F59E0B"
DANGER = "#EF4444"

LANGUAGE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("Auto (Detect)", ""),
    ("English", "en"),
    ("Hindi (हिन्दी)", "hi"),
    ("Hinglish (Roman Hindi)", "hinglish"),
)

ELEVENLABS_MODELS: tuple[str, ...] = (
    "eleven_flash_v2_5",
    "eleven_multilingual_v2",
)

PLANNER_PRESETS: tuple[str, ...] = (
    "openrouter:anthropic/claude-haiku-5.5",
    "openai:gpt-6-luna",
    "gemini:gemini-2.5-flash",
    "anthropic:claude-haiku-5-5",
    "ollama:qwen2.5vl:7b",
    "fake:demo",
)

STT_PRESETS: tuple[str, ...] = (
    "openai:gpt-4o-mini-transcribe",
    "gemini:gemini-2.5-flash",
    "whisper-local",
    "parakeet:v3",
    "off",
)

DECIDER_PRESETS: tuple[str, ...] = (
    "openai:gpt-6-luna",
    "gemini-decision:gemini-decision-2",
    "local",
)

_FALLBACK_INDIAN_VOICES: dict[str, dict[str, str]] = {
    "anika": {
        "voice_id": "EXAVITQu4vr4xnSDxMaL",
        "name": "Anika (Indian English / Hinglish)",
        "language": "hinglish",
    },
    "arjun": {
        "voice_id": "pNInz6obpgDQGcFmaJgB",
        "name": "Arjun (Hindi / Hinglish)",
        "language": "hi",
    },
    "neha": {
        "voice_id": "21m00Tcm4TlvDq8ikWAM",
        "name": "Neha (Warm Multilingual)",
        "language": "en",
    },
    "kabir": {
        "voice_id": "TxGEqnHWrfWFTfGW9XjX",
        "name": "Kabir (Clear Conversational)",
        "language": "en",
    },
}

_FORBIDDEN_CONFIG_TOKENS = ("api_key", "apikey", "secret", "password", "token")


def default_config_path() -> Path:
    return Path.home() / ".config" / "blueair" / "config.toml"


def generate_pin() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def detect_lan_ip() -> str:
    """Best-effort local LAN IPv4 address without sending network traffic."""
    candidates: list[str] = []
    try:
        candidates.extend(info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except OSError:
        pass
    for ip in candidates:
        if ip.startswith("192.168.") or ip.startswith("10."):
            return ip
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("10.255.255.255", 1))
        ip = sock.getsockname()[0]
        if ip.startswith("192.168.") or ip.startswith("10."):
            return ip
        if ip and not ip.startswith(("127.", "172.")):
            return ip
    except OSError:
        pass
    finally:
        sock.close()
    return next((ip for ip in candidates if ip.startswith("172.") and not ip.startswith(("172.16.", "172.17.", "172.18.", "172.19.", "172.2", "172.30.", "172.31."))), "127.0.0.1")


def _default_provider() -> str:
    if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        return "gemini:gemini-2.5-flash"
    if os.environ.get("OPENAI_API_KEY"):
        return "openai:gpt-4o-mini"
    return "gemini:gemini-2.5-flash"


def _default_stt() -> str:
    if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        return "gemini:gemini-2.5-flash"
    if os.environ.get("OPENAI_API_KEY"):
        return "openai:gpt-4o-mini-transcribe"
    return "whisper-local"


def gemini_key_status() -> tuple[bool, str]:
    key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    if not key:
        return False, "Missing — add a Google AI Studio API key (AIza...)"
    if key.startswith("AQ."):
        return False, "Vertex AQ.* key detected — use a Google AI Studio AIza... key"
    return True, "Configured for this session"


def elevenlabs_key_status() -> tuple[bool, str]:
    """Return (present, non-secret status string). Never exposes key characters."""
    for env_name in ("ELEVENLABS_API_KEY", "BLUEAIR_ELEVENLABS_API_KEY"):
        if os.environ.get(env_name, "").strip():
            return True, f"Configured via ${env_name}"
    return False, "Missing — set ELEVENLABS_API_KEY env var"


def get_indian_voice_presets() -> list[dict[str, str]]:
    """Return normalized Indian voice preset entries from `blueair.audio.tts.INDIAN_VOICE_PRESETS`."""
    raw: Any = None
    try:
        from ..audio import tts as tts_mod

        raw = getattr(tts_mod, "INDIAN_VOICE_PRESETS", None)
    except Exception:
        raw = None

    source = raw if raw else _FALLBACK_INDIAN_VOICES
    out: list[dict[str, str]] = []
    if isinstance(source, dict):
        for key, item in source.items():
            if isinstance(item, str):
                out.append({"key": str(key), "voice_id": item, "name": str(key).title(), "language": "hinglish"})
            elif isinstance(item, dict):
                vid = str(item.get("voice_id") or item.get("id") or "")
                label = str(item.get("name") or item.get("label") or key)
                raw_langs = item.get("languages")
                default_lang = ", ".join(str(x) for x in raw_langs) if isinstance(raw_langs, (list, tuple)) else ""
                lang = str(item.get("language") or default_lang)
                out.append({"key": str(key), "voice_id": vid, "name": label, "language": lang})
            else:
                vid = str(getattr(item, "voice_id", None) or getattr(item, "id", "") or "")
                label = str(getattr(item, "name", None) or getattr(item, "label", key))
                lang = str(getattr(item, "language", "") or "")
                out.append({"key": str(key), "voice_id": vid, "name": label, "language": lang})
    elif isinstance(source, (list, tuple)):
        for idx, item in enumerate(source):
            if isinstance(item, dict):
                key = str(item.get("key") or item.get("name") or f"preset_{idx}")
                out.append(
                    {
                        "key": key,
                        "voice_id": str(item.get("voice_id") or item.get("id") or ""),
                        "name": str(item.get("name") or key),
                        "language": str(item.get("language") or ""),
                    }
                )
            else:
                key = str(getattr(item, "key", None) or getattr(item, "name", f"preset_{idx}"))
                out.append(
                    {
                        "key": key,
                        "voice_id": str(getattr(item, "voice_id", None) or getattr(item, "id", "") or ""),
                        "name": str(getattr(item, "name", key)),
                        "language": str(getattr(item, "language", "") or ""),
                    }
                )
    return out


def validate_language(code: str | None) -> str:
    raw = (code or "").strip().lower().replace("_", "-")
    if raw in ("", "auto", "detect"):
        return ""
    if raw in ("hinglish", "hi-latn"):
        return "hinglish"
    if raw in ("en", "hi"):
        return raw
    try:
        from ..audio.stt import normalize_language

        return normalize_language(raw)
    except Exception:
        if len(raw) in (2, 3) and raw.isalpha():
            return raw
        raise ValueError(f"unsupported language {code!r}") from None


def validate_relay_url(url: str | None) -> str:
    cleaned = (url or "").strip()
    if not cleaned:
        return ""
    parts = urlsplit(cleaned)
    if parts.scheme != "wss" or not parts.hostname:
        raise ValueError("Remote relay URL must be empty or a secure wss:// URL")
    if parts.username is not None or parts.password is not None:
        raise ValueError("Remote relay URL must not contain embedded credentials")
    return cleaned


def validate_api_base_url(url: str | None) -> str:
    from ..cloud.sync import validate_api_base_url as _validate_api

    return _validate_api(url)


def validate_brain_ws_url(url: str | None) -> str:
    from ..cloud.sync import validate_ws_url as _validate_ws

    return _validate_ws(url)


@dataclass
class SettingsState:
    # General & Language
    stt_language: str = ""
    ptt_hotkey: str = "Ctrl+Space"

    # Voice & ElevenLabs (API key is NEVER stored here or in config.toml)
    tts_enabled: bool = True
    tts_voice_id: str = "anika"
    tts_model_id: str = "eleven_flash_v2_5"
    tts_stability: float = 0.45
    tts_similarity: float = 0.78
    tts_style: float = 0.15
    tts_local_playback: bool = True

    # Models & Safety
    provider: str = field(default_factory=_default_provider)
    decider: str = field(default_factory=lambda: "openai:gpt-4o-mini" if os.environ.get("OPENAI_API_KEY") else "local")
    stt: str = field(default_factory=_default_stt)
    confirmations: bool = True

    # Cloud & Multi-Device Server Configuration
    server_mode: str = "lan"
    api_base_url: str = "https://soqgylafkwrrvlvuwbhw.supabase.co/functions/v1/blueair-relay"
    brain_ws_url: str = ""
    supabase_url: str = "https://soqgylafkwrrvlvuwbhw.supabase.co"

    # Blue Air Link
    link_enabled: bool = True
    link_host: str = field(default_factory=detect_lan_ip)
    link_port: int = 8766
    link_pin: str = field(default_factory=generate_pin)
    link_device_id: str = field(default_factory=lambda: secrets.token_hex(8))
    link_device_name: str = field(default_factory=socket.gethostname)
    link_relay_url: str = ""
    link_clipboard_sync: bool = True
    connected_phone_name: str | None = None
    connected_phone_id: str | None = None

    def rotate_pin(self) -> str:
        self.link_pin = generate_pin()
        return self.link_pin

    def pairing_uri(self) -> str:
        try:
            from ..link import PairingInfo

            info = PairingInfo(
                host=self.link_host,
                port=self.link_port,
                pin=self.link_pin,
                device_id=self.link_device_id,
                device_name=self.link_device_name,
                relay_url=self.link_relay_url,
            )
            return info.to_uri()
        except Exception:
            params: dict[str, str] = {
                "host": self.link_host,
                "port": str(self.link_port),
                "pin": self.link_pin,
                "id": self.link_device_id,
                "name": self.link_device_name,
            }
            if self.link_relay_url:
                params["relay"] = self.link_relay_url
            return "blueair://pair?" + urlencode(params)

    def qr_payload(self) -> str:
        try:
            from ..link import PairingInfo

            info = PairingInfo(
                host=self.link_host,
                port=self.link_port,
                pin=self.link_pin,
                device_id=self.link_device_id,
                device_name=self.link_device_name,
                relay_url=self.link_relay_url,
            )
            return info.to_qr_payload()
        except Exception:
            return self.pairing_uri()

    def validate(self) -> None:
        self.stt_language = validate_language(self.stt_language)
        self.ptt_hotkey = parse_hotkey(self.ptt_hotkey).label
        if self.server_mode not in {"local", "lan", "cloud"}:
            self.server_mode = "lan"
        self.api_base_url = validate_api_base_url(self.api_base_url)
        self.brain_ws_url = validate_brain_ws_url(self.brain_ws_url)
        self.link_relay_url = validate_relay_url(self.link_relay_url)
        if not 1 <= int(self.link_port) <= 65535:
            raise ValueError(f"invalid link_port {self.link_port!r}")
        if self.tts_model_id not in ELEVENLABS_MODELS and not self.tts_model_id.strip():
            self.tts_model_id = ELEVENLABS_MODELS[0]


def load_settings_state(config_path: Path | None = None) -> SettingsState:
    """Load non-secret settings from Config and optional `[windows_ui]` TOML table."""
    from ..config import load_config

    cfg = load_config(config_path)
    state = SettingsState(
        stt_language=getattr(cfg, "stt_language", ""),
        tts_enabled=getattr(cfg, "tts", "elevenlabs") != "off",
        tts_voice_id=getattr(cfg, "tts_voice_id", "") or "anika",
        tts_model_id=getattr(cfg, "tts_model_id", "") or "eleven_flash_v2_5",
        tts_stability=float(getattr(cfg, "tts_stability", 0.45)),
        tts_similarity=float(getattr(cfg, "tts_similarity", 0.78)),
        tts_style=float(getattr(cfg, "tts_style", 0.15)),
        tts_local_playback=bool(getattr(cfg, "tts_local_playback", True)),
        provider=cfg.provider,
        decider=cfg.decider,
        stt=cfg.stt,
        confirmations=bool(cfg.confirmations),
        server_mode=str(getattr(cfg, "server_mode", "lan") or "lan"),
        api_base_url=str(getattr(cfg, "api_base_url", "") or ""),
        brain_ws_url=str(getattr(cfg, "brain_ws_url", "") or ""),
        supabase_url=str(getattr(cfg, "supabase_url", "") or ""),
    )

    try:
        from ..link import DEFAULT_LINK_PORT

        state.link_port = int(DEFAULT_LINK_PORT)
    except Exception:
        pass

    candidate = Path(config_path).expanduser() if config_path else default_config_path()
    if candidate.is_file():
        try:
            raw = tomllib.loads(candidate.read_bytes().decode("utf-8-sig"))
            ui_sec = raw.get("windows_ui")
            if isinstance(ui_sec, dict):
                if isinstance(ui_sec.get("ptt_hotkey"), str):
                    state.ptt_hotkey = parse_hotkey(ui_sec["ptt_hotkey"]).label
                if isinstance(ui_sec.get("link_enabled"), bool):
                    state.link_enabled = ui_sec["link_enabled"]
                if isinstance(ui_sec.get("link_relay_url"), str):
                    state.link_relay_url = validate_relay_url(ui_sec["link_relay_url"])
                if isinstance(ui_sec.get("link_clipboard_sync"), bool):
                    state.link_clipboard_sync = ui_sec["link_clipboard_sync"]
                if isinstance(ui_sec.get("link_device_id"), str) and ui_sec["link_device_id"].strip():
                    state.link_device_id = ui_sec["link_device_id"].strip()
                if isinstance(ui_sec.get("server_mode"), str) and ui_sec["server_mode"] in {"local", "lan", "cloud"}:
                    state.server_mode = ui_sec["server_mode"]
                if isinstance(ui_sec.get("api_base_url"), str):
                    state.api_base_url = validate_api_base_url(ui_sec["api_base_url"])
                if isinstance(ui_sec.get("brain_ws_url"), str):
                    state.brain_ws_url = validate_brain_ws_url(ui_sec["brain_ws_url"])
                if isinstance(ui_sec.get("supabase_url"), str):
                    state.supabase_url = ui_sec["supabase_url"].strip()
        except Exception:
            pass
    return state


def _toml_value(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return str(val)
    text = str(val).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{text}"'


def _assert_no_secret_keys(data: dict[str, Any]) -> None:
    for k, v in data.items():
        lk = str(k).lower()
        if any(tok in lk for tok in _FORBIDDEN_CONFIG_TOKENS):
            raise ValueError(f"refusing to write secret-like key {k!r} to config.toml")
        if isinstance(v, dict):
            _assert_no_secret_keys(v)


def save_settings_to_config(state: SettingsState, path: Path | None = None) -> Path:
    """Persist non-secret settings to TOML. API keys are NEVER written to config.toml."""
    state.validate()
    target = Path(path).expanduser() if path is not None else default_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)

    existing: dict[str, Any] = {}
    if target.is_file():
        try:
            existing = tomllib.loads(target.read_bytes().decode("utf-8-sig"))
        except Exception:
            existing = {}

    # Strip any forbidden secret-like keys if somehow present, and never store keys.
    cleaned_existing: dict[str, Any] = {}
    for k, v in existing.items():
        lk = str(k).lower()
        if any(tok in lk for tok in _FORBIDDEN_CONFIG_TOKENS):
            continue
        cleaned_existing[k] = v

    top_updates: dict[str, Any] = {
        "provider": state.provider,
        "decider": state.decider,
        "stt": state.stt,
        "stt_language": state.stt_language,
        "confirmations": bool(state.confirmations),
        "tts": "elevenlabs" if state.tts_enabled else "off",
        "tts_voice_id": state.tts_voice_id,
        "tts_model_id": state.tts_model_id,
        "tts_local_playback": bool(state.tts_local_playback),
    }
    ui_updates: dict[str, Any] = {
        "server_mode": state.server_mode,
        "api_base_url": state.api_base_url,
        "brain_ws_url": state.brain_ws_url,
        "supabase_url": state.supabase_url,
        "ptt_hotkey": state.ptt_hotkey,
        "link_enabled": bool(state.link_enabled),
        "link_relay_url": state.link_relay_url,
        "link_clipboard_sync": bool(state.link_clipboard_sync),
        "link_device_id": state.link_device_id,
    }
    _assert_no_secret_keys(top_updates)
    _assert_no_secret_keys(ui_updates)

    merged_top = {k: v for k, v in cleaned_existing.items() if not isinstance(v, dict)}
    merged_top.update(top_updates)
    merged_tables = {k: dict(v) for k, v in cleaned_existing.items() if isinstance(v, dict)}
    win_table = merged_tables.get("windows_ui", {})
    win_table.update(ui_updates)
    merged_tables["windows_ui"] = win_table

    lines = ["# Blue Air configuration (non-secret settings only; API keys stay in environment variables)"]
    for k, v in merged_top.items():
        if isinstance(v, list):
            items = ", ".join(_toml_value(x) for x in v)
            lines.append(f"{k} = [{items}]")
        else:
            lines.append(f"{k} = {_toml_value(v)}")
    for tbl, body in merged_tables.items():
        lines.append("")
        lines.append(f"[{tbl}]")
        for k, v in body.items():
            if isinstance(v, list):
                items = ", ".join(_toml_value(x) for x in v)
                lines.append(f"{k} = [{items}]")
            else:
                lines.append(f"{k} = {_toml_value(v)}")
    lines.append("")
    target.write_text("\n".join(lines), encoding="utf-8")
    return target


class SettingsWindow:
    """4-tab dark-theme Tkinter Settings window."""

    def __init__(
        self,
        parent,
        state: SettingsState,
        *,
        initial_tab: int = 0,
        on_apply: Callable[[SettingsState], None] | None = None,
        on_test_voice: Callable[[SettingsState], None] | None = None,
        on_rotate_pin: Callable[[SettingsState], str] | None = None,
        on_close: Callable[[], None] | None = None,
    ) -> None:
        import tkinter as tk
        from tkinter import ttk

        self.tk = tk
        self.ttk = ttk
        self.state = state
        self.on_apply = on_apply
        self.on_test_voice = on_test_voice
        self.on_rotate_pin = on_rotate_pin
        self.on_close = on_close

        self.win = tk.Toplevel(parent)
        self.win.title("Blue Air Settings")
        self.win.configure(bg=BG_DARK)
        self.win.geometry("560x540")
        self.win.minsize(520, 480)
        self.win.attributes("-topmost", True)
        self.win.protocol("WM_DELETE_WINDOW", self.close)

        self._style_ttk()

        header = tk.Frame(self.win, bg=BG_DARK, padx=16, pady=12)
        header.pack(fill="x")
        tk.Label(
            header,
            text="Blue Air Settings",
            fg=TEXT_PRIMARY,
            bg=BG_DARK,
            font=("Segoe UI", 13, "bold"),
        ).pack(side="left")
        self.status_lbl = tk.Label(
            header,
            text="",
            fg=ACCENT,
            bg=BG_DARK,
            font=("Segoe UI", 9),
        )
        self.status_lbl.pack(side="right")

        self.notebook = ttk.Notebook(self.win, style="BlueAir.TNotebook")
        self.notebook.pack(fill="both", expand=True, padx=14, pady=(0, 10))

        self._build_general_tab()
        self._build_voice_tab()
        self._build_models_tab()
        self._build_link_tab()

        if 0 <= initial_tab < 4:
            self.notebook.select(initial_tab)

        footer = tk.Frame(self.win, bg=BG_DARK, padx=16, pady=10)
        footer.pack(fill="x")
        tk.Button(
            footer,
            text="Close",
            command=self.close,
            bg=BG_SURFACE,
            fg=TEXT_MUTED,
            activebackground=BG_INPUT,
            activeforeground=TEXT_PRIMARY,
            relief="flat",
            padx=14,
            pady=6,
        ).pack(side="right", padx=(8, 0))
        tk.Button(
            footer,
            text="Save & Apply",
            command=self._save_and_apply,
            bg=ACCENT,
            fg=BG_DARK,
            activebackground="#7DD3FC",
            activeforeground=BG_DARK,
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=16,
            pady=6,
        ).pack(side="right")

    def _style_ttk(self) -> None:
        style = self.ttk.Style(self.win)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("BlueAir.TNotebook", background=BG_DARK, borderwidth=0)
        style.configure(
            "BlueAir.TNotebook.Tab",
            background=BG_SURFACE,
            foreground=TEXT_MUTED,
            padding=(12, 6),
            font=("Segoe UI", 9),
        )
        style.map(
            "BlueAir.TNotebook.Tab",
            background=[("selected", BG_INPUT)],
            foreground=[("selected", ACCENT)],
        )

    def _make_tab(self, title: str):
        frame = self.tk.Frame(self.notebook, bg=BG_SURFACE, padx=16, pady=14)
        self.notebook.add(frame, text=title)
        return frame

    def _build_general_tab(self) -> None:
        tk = self.tk
        tab = self._make_tab("General & Language")

        tk.Label(
            tab,
            text="Spoken & Reply Language",
            fg=TEXT_PRIMARY,
            bg=BG_SURFACE,
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w")
        tk.Label(
            tab,
            text="Controls speech-to-text, reply language, and ElevenLabs voice selection.",
            fg=TEXT_MUTED,
            bg=BG_SURFACE,
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=(2, 8))

        self.lang_var = tk.StringVar(value=self.state.stt_language)
        for label, code in LANGUAGE_OPTIONS:
            tk.Radiobutton(
                tab,
                text=label,
                variable=self.lang_var,
                value=code,
                bg=BG_SURFACE,
                fg=TEXT_PRIMARY,
                selectcolor=BG_INPUT,
                activebackground=BG_SURFACE,
                activeforeground=ACCENT,
                font=("Segoe UI", 9),
            ).pack(anchor="w", pady=2)

        tk.Label(
            tab,
            text="Push-to-Talk Global Hotkey",
            fg=TEXT_PRIMARY,
            bg=BG_SURFACE,
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w", pady=(16, 4))
        self.hotkey_var = tk.StringVar(value=self.state.ptt_hotkey)
        self.ttk.Combobox(
            tab,
            textvariable=self.hotkey_var,
            values=list(HOTKEY_PRESETS),
            width=26,
        ).pack(anchor="w")
        tk.Label(
            tab,
            text="Emergency Stop is always bound to Esc twice (Esc x2) or the red Stop button.",
            fg=TEXT_MUTED,
            bg=BG_SURFACE,
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=(6, 0))

    def _build_voice_tab(self) -> None:
        tk = self.tk
        tab = self._make_tab("Voice & ElevenLabs")

        self.tts_enabled_var = tk.BooleanVar(value=self.state.tts_enabled)
        tk.Checkbutton(
            tab,
            text="Enable ElevenLabs spoken replies (local PCM16 24kHz playback)",
            variable=self.tts_enabled_var,
            bg=BG_SURFACE,
            fg=TEXT_PRIMARY,
            selectcolor=BG_INPUT,
            activebackground=BG_SURFACE,
            activeforeground=ACCENT,
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w", pady=(0, 10))

        presets = get_indian_voice_presets()
        self._preset_map = {f"{p['name']} [{p['key']}]": p["key"] for p in presets}
        current_label = next(
            (lbl for lbl, key in self._preset_map.items() if key == self.state.tts_voice_id),
            self.state.tts_voice_id,
        )

        tk.Label(tab, text="Indian Voice Preset", fg=TEXT_PRIMARY, bg=BG_SURFACE, font=("Segoe UI", 9, "bold")).pack(
            anchor="w"
        )
        self.voice_preset_var = tk.StringVar(value=current_label)
        preset_cb = self.ttk.Combobox(
            tab,
            textvariable=self.voice_preset_var,
            values=list(self._preset_map.keys()),
            width=42,
        )
        preset_cb.pack(anchor="w", pady=(3, 10))
        preset_cb.bind("<<ComboboxSelected>>", self._on_voice_preset_selected)

        tk.Label(
            tab,
            text="Voice Preset Key or Custom ElevenLabs Voice ID",
            fg=TEXT_PRIMARY,
            bg=BG_SURFACE,
            font=("Segoe UI", 9),
        ).pack(anchor="w")
        self.voice_id_var = tk.StringVar(value=self.state.tts_voice_id)
        tk.Entry(
            tab,
            textvariable=self.voice_id_var,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=ACCENT,
            relief="flat",
            width=44,
        ).pack(anchor="w", pady=(3, 10), ipady=4)

        tk.Label(tab, text="ElevenLabs Model", fg=TEXT_PRIMARY, bg=BG_SURFACE, font=("Segoe UI", 9, "bold")).pack(
            anchor="w"
        )
        self.tts_model_var = tk.StringVar(value=self.state.tts_model_id)
        self.ttk.Combobox(
            tab,
            textvariable=self.tts_model_var,
            values=list(ELEVENLABS_MODELS),
            width=30,
        ).pack(anchor="w", pady=(3, 12))

        key_ok, key_msg = elevenlabs_key_status()
        self.key_status_lbl = tk.Label(
            tab,
            text=f"ELEVENLABS_API_KEY: {key_msg}",
            fg=SUCCESS if key_ok else WARNING,
            bg=BG_SURFACE,
            font=("Segoe UI", 9, "bold"),
        )
        self.key_status_lbl.pack(anchor="w", pady=(2, 4))

        tk.Label(
            tab,
            text="Session-only override (kept in memory only — NEVER written to config.toml or logs):",
            fg=TEXT_MUTED,
            bg=BG_SURFACE,
            font=("Segoe UI", 8),
        ).pack(anchor="w")
        key_row = tk.Frame(tab, bg=BG_SURFACE)
        key_row.pack(fill="x", pady=(4, 12))
        self.session_key_var = tk.StringVar(value="")
        tk.Entry(
            key_row,
            textvariable=self.session_key_var,
            show="*",
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=ACCENT,
            relief="flat",
            width=34,
        ).pack(side="left", ipady=4)
        tk.Button(
            key_row,
            text="Apply to Session",
            command=self._apply_session_elevenlabs_key,
            bg=BG_INPUT,
            fg=ACCENT,
            relief="flat",
            padx=10,
            pady=4,
        ).pack(side="left", padx=(8, 0))

        tk.Button(
            tab,
            text="Test Voice",
            command=self._handle_test_voice,
            bg=ACCENT,
            fg=BG_DARK,
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=14,
            pady=5,
        ).pack(anchor="w")

    def _on_voice_preset_selected(self, _event=None) -> None:
        chosen = self.voice_preset_var.get()
        if chosen in self._preset_map:
            self.voice_id_var.set(self._preset_map[chosen])

    def _apply_session_elevenlabs_key(self) -> None:
        val = self.session_key_var.get().strip()
        if not val:
            return
        os.environ["ELEVENLABS_API_KEY"] = val
        self.session_key_var.set("")
        ok, msg = elevenlabs_key_status()
        self.key_status_lbl.configure(
            text=f"ELEVENLABS_API_KEY: {msg} (session only)",
            fg=SUCCESS if ok else WARNING,
        )
        self.status_lbl.configure(text="Session key applied (not saved to disk)", fg=SUCCESS)

    def _apply_session_gemini_key(self) -> None:
        val = self.gemini_key_var.get().strip()
        if val.startswith("AQ."):
            self.gemini_status_lbl.configure(text="Vertex AQ.* key detected — use a Google AI Studio AIza... key", fg=WARNING)
            return
        if not val.startswith("AIza"):
            self.gemini_status_lbl.configure(text="Enter a Google AI Studio key beginning with AIza", fg=WARNING)
            return
        os.environ["GEMINI_API_KEY"] = val
        self.gemini_key_var.set("")
        self.gemini_status_lbl.configure(text="GEMINI_API_KEY: Configured for this session", fg=SUCCESS)
        self.status_lbl.configure(text="Gemini session key applied (not saved to disk)", fg=SUCCESS)

    def _handle_test_voice(self) -> None:
        self._collect_to_state()
        if self.on_test_voice:
            self.on_test_voice(self.state)
            self.status_lbl.configure(text="Testing voice...", fg=ACCENT)

    def _build_models_tab(self) -> None:
        tk = self.tk
        tab = self._make_tab("Models & Safety")

        tk.Label(
            tab, text="Planner Provider / Model", fg=TEXT_PRIMARY, bg=BG_SURFACE, font=("Segoe UI", 9, "bold")
        ).pack(anchor="w")
        key_ok, key_msg = gemini_key_status()
        self.gemini_status_lbl = tk.Label(tab, text=f"GEMINI_API_KEY: {key_msg}", fg=SUCCESS if key_ok else TEXT_MUTED, bg=BG_SURFACE)
        self.gemini_status_lbl.pack(anchor="w")
        self.gemini_key_var = tk.StringVar(value="")
        tk.Entry(tab, textvariable=self.gemini_key_var, show="•", bg=BG_INPUT, fg=TEXT_PRIMARY,
                 insertbackground=ACCENT, relief="flat", width=46).pack(anchor="w", pady=(3, 2), ipady=4)
        tk.Button(tab, text="Use Gemini key for this session", command=self._apply_session_gemini_key,
                  bg=BG_INPUT, fg=TEXT_PRIMARY, relief="flat").pack(anchor="w", pady=(0, 8))
        self.provider_var = tk.StringVar(value=self.state.provider)
        self.ttk.Combobox(tab, textvariable=self.provider_var, values=list(PLANNER_PRESETS), width=46).pack(
            anchor="w", pady=(3, 10)
        )

        tk.Label(
            tab, text="Speech-to-Text (STT) Provider", fg=TEXT_PRIMARY, bg=BG_SURFACE, font=("Segoe UI", 9, "bold")
        ).pack(anchor="w")
        self.stt_var = tk.StringVar(value=self.state.stt)
        self.ttk.Combobox(tab, textvariable=self.stt_var, values=list(STT_PRESETS), width=46).pack(
            anchor="w", pady=(3, 10)
        )

        tk.Label(tab, text="Safety Decider", fg=TEXT_PRIMARY, bg=BG_SURFACE, font=("Segoe UI", 9, "bold")).pack(
            anchor="w"
        )
        self.decider_var = tk.StringVar(value=self.state.decider)
        self.ttk.Combobox(tab, textvariable=self.decider_var, values=list(DECIDER_PRESETS), width=46).pack(
            anchor="w", pady=(3, 14)
        )

        self.confirm_var = tk.BooleanVar(value=self.state.confirmations)
        tk.Checkbutton(
            tab,
            text="Ask confirmation before high-risk actions (send, delete, pay, credentials)",
            variable=self.confirm_var,
            bg=BG_SURFACE,
            fg=TEXT_PRIMARY,
            selectcolor=BG_INPUT,
            activebackground=BG_SURFACE,
            activeforeground=ACCENT,
            font=("Segoe UI", 9),
        ).pack(anchor="w")

    def _build_link_tab(self) -> None:
        tk = self.tk
        tab = self._make_tab("Blue Air Link")

        top = tk.Frame(tab, bg=BG_SURFACE)
        top.pack(fill="x")

        self.link_enabled_var = tk.BooleanVar(value=self.state.link_enabled)
        tk.Checkbutton(
            top,
            text=f"Enable LAN Pairing Server (port {self.state.link_port})",
            variable=self.link_enabled_var,
            bg=BG_SURFACE,
            fg=TEXT_PRIMARY,
            selectcolor=BG_INPUT,
            activebackground=BG_SURFACE,
            activeforeground=ACCENT,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left")

        phone_text = (
            f"Connected: {self.state.connected_phone_name}"
            if self.state.connected_phone_name
            else "No Android phone connected"
        )
        self.phone_status_lbl = tk.Label(
            top,
            text=phone_text,
            fg=SUCCESS if self.state.connected_phone_name else TEXT_MUTED,
            bg=BG_SURFACE,
            font=("Segoe UI", 9, "bold"),
        )
        self.phone_status_lbl.pack(side="right")

        mid = tk.Frame(tab, bg=BG_SURFACE, pady=10)
        mid.pack(fill="x")

        self.qr_canvas = tk.Canvas(mid, width=180, height=180, bg="#F8FAFC", highlightthickness=0)
        self.qr_canvas.pack(side="left", padx=(0, 14))

        right = tk.Frame(mid, bg=BG_SURFACE)
        right.pack(side="left", fill="both", expand=True)

        tk.Label(right, text="6-Digit Pairing PIN", fg=TEXT_MUTED, bg=BG_SURFACE, font=("Segoe UI", 9)).pack(anchor="w")
        self.pin_lbl = tk.Label(
            right,
            text=self.state.link_pin,
            fg=ACCENT,
            bg=BG_SURFACE,
            font=("Consolas", 20, "bold"),
        )
        self.pin_lbl.pack(anchor="w", pady=(2, 6))

        tk.Button(
            right,
            text="Rotate PIN",
            command=self._handle_rotate_pin,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            relief="flat",
            padx=12,
            pady=4,
        ).pack(anchor="w", pady=(0, 8))

        self.uri_lbl = tk.Label(
            right,
            text=f"Host: {self.state.link_host}:{self.state.link_port}",
            fg=TEXT_MUTED,
            bg=BG_SURFACE,
            font=("Segoe UI", 8),
            wraplength=280,
            justify="left",
        )
        self.uri_lbl.pack(anchor="w")
        tk.Label(right, text="Advertised PC LAN IP", fg=TEXT_MUTED, bg=BG_SURFACE).pack(anchor="w", pady=(8, 1))
        self.link_host_var = tk.StringVar(value=self.state.link_host)
        self.link_host_var.trace_add("write", lambda *_: self._refresh_host_qr())
        tk.Entry(right, textvariable=self.link_host_var, bg=BG_INPUT, fg=TEXT_PRIMARY,
                 insertbackground=ACCENT, relief="flat", width=24).pack(anchor="w", ipady=4)

        tk.Label(
            tab,
            text="Server Mode (cloud / lan / local) & Cloud API Base URL",
            fg=TEXT_PRIMARY,
            bg=BG_SURFACE,
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(6, 2))
        mode_row = tk.Frame(tab, bg=BG_SURFACE)
        mode_row.pack(fill="x", pady=(0, 4))
        self.server_mode_var = tk.StringVar(value=self.state.server_mode)
        self.ttk.Combobox(
            mode_row,
            textvariable=self.server_mode_var,
            values=("lan", "cloud", "local"),
            width=10,
            state="readonly",
        ).pack(side="left", padx=(0, 8))
        self.api_base_var = tk.StringVar(value=self.state.api_base_url)
        tk.Entry(
            mode_row,
            textvariable=self.api_base_var,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=ACCENT,
            relief="flat",
            width=40,
        ).pack(side="left", ipady=4)

        tk.Label(
            tab,
            text="Brain WebSocket URL (optional override, e.g. wss://... or ws://127.0.0.1:8765/v1/session)",
            fg=TEXT_PRIMARY,
            bg=BG_SURFACE,
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(4, 2))
        self.brain_ws_var = tk.StringVar(value=self.state.brain_ws_url)
        tk.Entry(
            tab,
            textvariable=self.brain_ws_var,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=ACCENT,
            relief="flat",
            width=54,
        ).pack(anchor="w", pady=(0, 6), ipady=4)

        tk.Label(
            tab,
            text="Optional Remote WebSocket Relay URL (wss://...)",
            fg=TEXT_PRIMARY,
            bg=BG_SURFACE,
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(4, 2))
        self.relay_var = tk.StringVar(value=self.state.link_relay_url)
        tk.Entry(
            tab,
            textvariable=self.relay_var,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=ACCENT,
            relief="flat",
            width=54,
        ).pack(anchor="w", pady=(0, 8), ipady=4)

        self.clipboard_sync_var = tk.BooleanVar(value=self.state.link_clipboard_sync)
        tk.Checkbutton(
            tab,
            text="Shared clipboard sync between Windows PC & Android",
            variable=self.clipboard_sync_var,
            bg=BG_SURFACE,
            fg=TEXT_PRIMARY,
            selectcolor=BG_INPUT,
            activebackground=BG_SURFACE,
            activeforeground=ACCENT,
            font=("Segoe UI", 9),
        ).pack(anchor="w")

        self.refresh_qr()

    def refresh_qr(self) -> None:
        try:
            payload = self.state.qr_payload()
            render_tk_canvas(self.qr_canvas, payload, pixel_size=180, dark=BG_DARK, light=TEXT_PRIMARY)
            self.pin_lbl.configure(text=self.state.link_pin)
            self.uri_lbl.configure(text=f"Host: {self.state.link_host}:{self.state.link_port}")
        except Exception as exc:
            self.status_lbl.configure(text=f"QR error: {exc}", fg=DANGER)

    def _refresh_host_qr(self) -> None:
        self.state.link_host = self.link_host_var.get().strip()
        self.refresh_qr()

    def _handle_rotate_pin(self) -> None:
        if self.on_rotate_pin:
            self.state.link_pin = self.on_rotate_pin(self.state)
        else:
            self.state.rotate_pin()
        self.refresh_qr()
        self.status_lbl.configure(text="Pairing PIN rotated", fg=ACCENT)

    def update_phone_status(self, device_name: str | None) -> None:
        self.state.connected_phone_name = device_name
        if device_name:
            self.phone_status_lbl.configure(text=f"Connected: {device_name}", fg=SUCCESS)
        else:
            self.phone_status_lbl.configure(text="No Android phone connected", fg=TEXT_MUTED)

    def _collect_to_state(self) -> None:
        self.state.stt_language = self.lang_var.get()
        self.state.ptt_hotkey = self.hotkey_var.get()
        self.state.tts_enabled = bool(self.tts_enabled_var.get())
        self.state.tts_voice_id = self.voice_id_var.get().strip() or "anika"
        self.state.tts_model_id = self.tts_model_var.get().strip() or "eleven_flash_v2_5"
        self.state.provider = self.provider_var.get().strip()
        self.state.stt = self.stt_var.get().strip()
        self.state.decider = self.decider_var.get().strip()
        self.state.confirmations = bool(self.confirm_var.get())
        self.state.server_mode = self.server_mode_var.get().strip() or "lan"
        self.state.api_base_url = self.api_base_var.get().strip()
        self.state.brain_ws_url = self.brain_ws_var.get().strip()
        self.state.link_enabled = bool(self.link_enabled_var.get())
        self.state.link_relay_url = self.relay_var.get().strip()
        self.state.link_clipboard_sync = bool(self.clipboard_sync_var.get())

    def _save_and_apply(self) -> None:
        try:
            self._collect_to_state()
            self.state.validate()
            save_settings_to_config(self.state)
            self.refresh_qr()
            if self.on_apply:
                self.on_apply(self.state)
            self.status_lbl.configure(text="Saved & applied", fg=SUCCESS)
        except Exception as exc:
            self.status_lbl.configure(text=str(exc), fg=DANGER)

    def focus_tab(self, index: int) -> None:
        if 0 <= index < 4:
            self.notebook.select(index)
        self.win.deiconify()
        self.win.lift()

    def close(self) -> None:
        if self.on_close:
            self.on_close()
        try:
            self.win.destroy()
        except Exception:
            pass
