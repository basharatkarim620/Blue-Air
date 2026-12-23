"""Global Push-to-Talk hotkey (Ctrl+Space / configurable) and double-Esc emergency kill switch.

Uses `blueair.safety.killswitch.KillSwitch` and `blueair.act.interrupt_win`
for listen-only WH_KEYBOARD_LL hooking on Windows, with clean pure-Python state
handling for headless/unit testing.
"""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
import sys
import threading
import time
from typing import Callable

from ..act import interrupt_win
from ..safety.killswitch import KillSwitch

VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_LWIN = 0x5B
VK_RWIN = 0x5C

_MODIFIER_VKS: dict[int, str] = {
    VK_SHIFT: "shift",
    VK_LSHIFT: "shift",
    VK_RSHIFT: "shift",
    VK_CONTROL: "ctrl",
    VK_LCONTROL: "ctrl",
    VK_RCONTROL: "ctrl",
    VK_MENU: "alt",
    VK_LMENU: "alt",
    VK_RMENU: "alt",
    VK_LWIN: "win",
    VK_RWIN: "win",
}

_MODIFIER_ALIASES: dict[str, str] = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "alt": "alt",
    "option": "alt",
    "shift": "shift",
    "win": "win",
    "super": "win",
    "cmd": "win",
}

_KEY_VK: dict[str, int] = {
    "space": VK_SPACE,
    "spacebar": VK_SPACE,
    "esc": VK_ESCAPE,
    "escape": VK_ESCAPE,
    "tab": 0x09,
    "return": 0x0D,
    "enter": 0x0D,
    "capslock": 0x14,
}
for _i in range(1, 13):
    _KEY_VK[f"f{_i}"] = 0x6F + _i
for _ch in "abcdefghijklmnopqrstuvwxyz":
    _KEY_VK[_ch] = ord(_ch.upper())
for _ch in "0123456789":
    _KEY_VK[_ch] = ord(_ch)

HOTKEY_PRESETS: tuple[str, ...] = (
    "Ctrl+Space",
    "Ctrl+Shift+Space",
    "Alt+Space",
    "F8",
    "F9",
)


@dataclass(frozen=True)
class HotkeySpec:
    modifiers: frozenset[str]
    vk_code: int
    label: str


def parse_hotkey(spec: str | None) -> HotkeySpec:
    """Parse a human-readable hotkey like 'Ctrl+Space' or 'F8' into a HotkeySpec."""
    raw = (spec or "Ctrl+Space").strip()
    if not raw:
        raw = "Ctrl+Space"
    parts = [p.strip().lower() for p in raw.replace("-", "+").split("+") if p.strip()]
    if not parts:
        raise ValueError(f"empty hotkey {spec!r}")
    mods: set[str] = set()
    main_vk: int | None = None
    main_label: str = ""
    for part in parts:
        if part in _MODIFIER_ALIASES:
            mods.add(_MODIFIER_ALIASES[part])
        elif part in _KEY_VK:
            if main_vk is not None:
                raise ValueError(f"hotkey {spec!r} has multiple non-modifier keys")
            main_vk = _KEY_VK[part]
            main_label = part.upper() if len(part) == 1 or part.startswith("f") else part.capitalize()
        else:
            raise ValueError(f"unknown key {part!r} in hotkey {spec!r}")
    if main_vk is None:
        raise ValueError(f"hotkey {spec!r} requires a primary key (e.g. Space or F8)")
    if main_vk == VK_ESCAPE and not mods:
        raise ValueError("bare Escape is reserved for the emergency kill switch")
    ordered_mods = [m.capitalize() for m in ("ctrl", "alt", "shift", "win") if m in mods]
    label = "+".join([*ordered_mods, main_label])
    return HotkeySpec(modifiers=frozenset(mods), vk_code=main_vk, label=label)


def release_win32_modifiers() -> list[str]:
    """Best-effort release of any physically/logically stuck modifier keys on Windows."""
    if sys.platform != "win32":
        return []
    try:
        from ..act.events import OSEvent
        from ..act.windows import WindowsBackend

        backend = WindowsBackend()
        released: list[str] = []
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        checks = (
            ("control", (VK_LCONTROL, VK_RCONTROL, VK_CONTROL)),
            ("option", (VK_LMENU, VK_RMENU, VK_MENU)),
            ("shift", (VK_LSHIFT, VK_RSHIFT, VK_SHIFT)),
            ("cmd", (VK_LWIN, VK_RWIN)),
        )
        for name, vks in checks:
            if any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in vks):
                backend.post(OSEvent("key_up", key=name))
                released.append(name)
        return released
    except Exception:
        return []


class HotkeyManager:
    """Coordinates Push-to-Talk hotkey and double-Esc emergency kill switch."""

    def __init__(
        self,
        *,
        ptt_hotkey: str = "Ctrl+Space",
        killswitch: KillSwitch | None = None,
        on_ptt_start: Callable[[], None] | None = None,
        on_ptt_stop: Callable[[], None] | None = None,
        on_kill: Callable[[str], None] | None = None,
        on_cancel_task: Callable[[], None] | None = None,
        on_barge_in: Callable[[], None] | None = None,
        on_link_stop: Callable[[], None] | None = None,
        release_modifiers: Callable[[], list[str]] | None = None,
        esc_window_s: float = 1.0,
    ) -> None:
        self.spec = parse_hotkey(ptt_hotkey)
        self.esc_window_s = esc_window_s
        self.killswitch = killswitch or KillSwitch(window_s=esc_window_s)
        self.on_ptt_start = on_ptt_start
        self.on_ptt_stop = on_ptt_stop
        self.on_kill = on_kill
        self.on_cancel_task = on_cancel_task
        self.on_barge_in = on_barge_in
        self.on_link_stop = on_link_stop
        self.release_modifiers = release_modifiers or release_win32_modifiers
        self.held_modifiers: set[str] = set()
        self.ptt_active = False
        self.kill_count = 0
        self.error: str | None = None
        self._lock = threading.Lock()
        self._hook_thread_id: int | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()

    def set_ptt_hotkey(self, spec: str) -> HotkeySpec:
        parsed = parse_hotkey(spec)
        with self._lock:
            self.spec = parsed
            self.ptt_active = False
        return parsed

    def reset_killswitch(self) -> None:
        with self._lock:
            self.killswitch = KillSwitch(window_s=self.esc_window_s)

    def trigger_emergency_stop(self, reason: str = "Esc pressed twice") -> None:
        """Execute full kill-switch stop: cancel task, barge_in TTS, send link.stop, release modifiers."""
        with self._lock:
            self.killswitch.trigger(reason)
            self.kill_count += 1
            was_ptt = self.ptt_active
            self.ptt_active = False
        if was_ptt and self.on_ptt_stop:
            self.on_ptt_stop()
        if self.on_barge_in:
            self.on_barge_in()
        if self.on_cancel_task:
            self.on_cancel_task()
        if self.on_link_stop:
            self.on_link_stop()
        if self.release_modifiers:
            self.release_modifiers()
        if self.on_kill:
            self.on_kill(reason)

    def process_key_event(
        self,
        vk_code: int,
        is_down: bool,
        *,
        now: float | None = None,
        tagged: bool = False,
    ) -> str | None:
        """Pure-logic key processor (used both by WH_KEYBOARD_LL and unit tests)."""
        if tagged:
            return None
        t = time.monotonic() if now is None else now
        mod = _MODIFIER_VKS.get(vk_code)
        action: str | None = None
        trigger_kill = False

        with self._lock:
            if mod is not None:
                if is_down:
                    self.held_modifiers.add(mod)
                else:
                    self.held_modifiers.discard(mod)
                    if self.ptt_active and mod in self.spec.modifiers:
                        self.ptt_active = False
                        action = "ptt_stop"
            elif vk_code == VK_ESCAPE and is_down:
                if self.killswitch.on_escape(t):
                    trigger_kill = True
                    action = "kill"
            elif vk_code == self.spec.vk_code:
                if is_down and not self.ptt_active and self.spec.modifiers.issubset(self.held_modifiers):
                    self.ptt_active = True
                    action = "ptt_start"
                elif not is_down and self.ptt_active:
                    self.ptt_active = False
                    action = "ptt_stop"

        if trigger_kill:
            self.trigger_emergency_stop("Esc pressed twice")
        elif action == "ptt_start" and self.on_ptt_start:
            self.on_ptt_start()
        elif action == "ptt_stop" and self.on_ptt_stop:
            self.on_ptt_stop()
        return action

    def _run_hook(self) -> None:
        user32, kernel32 = interrupt_win._api()
        msg = ctypes.wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)

        def keyboard_proc(n_code, wparam, lparam):
            if n_code >= 0:
                try:
                    wp = int(wparam)
                    info = interrupt_win.KBDLLHOOKSTRUCT.from_address(int(lparam))
                    tagged = int(info.dwExtraInfo) == interrupt_win.OUR_TAG
                    if wp in (interrupt_win.WM_KEYDOWN, interrupt_win.WM_SYSKEYDOWN):
                        self.process_key_event(int(info.vkCode), True, tagged=tagged)
                    elif wp in (interrupt_win.WM_KEYUP, interrupt_win.WM_SYSKEYUP):
                        self.process_key_event(int(info.vkCode), False, tagged=tagged)
                except Exception:
                    pass
            return user32.CallNextHookEx(None, n_code, wparam, lparam)

        kb_proc = interrupt_win.HOOKPROC(keyboard_proc)
        hmod = kernel32.GetModuleHandleW(None)
        h_keyboard = user32.SetWindowsHookExW(interrupt_win.WH_KEYBOARD_LL, kb_proc, hmod, 0)
        if not h_keyboard:
            self.error = f"could not install global hotkey hook (Windows error {ctypes.get_last_error()})"
            self._ready.set()
            return
        self._hook_thread_id = int(kernel32.GetCurrentThreadId())
        self._ready.set()
        try:
            while True:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
        finally:
            user32.UnhookWindowsHookEx(h_keyboard)
            self._hook_thread_id = None

    def start(self, *, headless: bool = False) -> bool:
        """Install global Win32 keyboard hook unless headless or non-Windows."""
        if headless or sys.platform != "win32":
            return False
        if self._thread is not None and self._thread.is_alive():
            return True
        self._ready.clear()
        self.error = None
        self._thread = threading.Thread(target=self._run_hook, name="blueair-hotkeys", daemon=True)
        self._thread.start()
        if not self._ready.wait(2.0):
            self.error = "hotkey hook startup timed out"
            return False
        return self.error is None

    def stop(self) -> None:
        thread_id = self._hook_thread_id
        if thread_id:
            try:
                user32, _ = interrupt_win._api()
                user32.PostThreadMessageW(int(thread_id), interrupt_win.WM_QUIT, 0, 0)
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout=1.5)
        self._thread = None
        self._hook_thread_id = None
