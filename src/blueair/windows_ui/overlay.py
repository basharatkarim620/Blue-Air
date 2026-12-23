"""Minimalist dark Floating Overlay (headless state machine + borderless topmost Tk UI)."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
import time
from typing import Callable

from .settings import (
    ACCENT,
    BG_DARK,
    BG_INPUT,
    BG_SURFACE,
    BORDER_COLOR,
    DANGER,
    SUCCESS,
    TEXT_MUTED,
    TEXT_PRIMARY,
    WARNING,
)

VALID_MODES = ("dry-run", "guide", "drive")
VALID_STATUSES = ("Listening", "Thinking", "Working", "Paused", "Idle")

_PHONE_PATTERN = re.compile(
    r"^(?:phone\s+(?:pe|par|me|mein)|on\s+(?:my\s+)?phone|android\s+(?:pe|par)|फ़ोन\s+पर|फोन\s+पर)\s+(.+)$",
    re.I,
)
_PC_PATTERN = re.compile(
    r"^(?:pc\s+(?:pe|par)|computer\s+(?:pe|par)|on\s+(?:my\s+)?pc|desktop\s+(?:pe|par)|पीसी\s+पर)\s+(.+)$",
    re.I,
)
_CLIPBOARD_PHONE_PATTERN = re.compile(
    r"(?:phone\s+(?:pe|par)\s+clipboard\s+(?:bhejo|send)|send\s+clipboard\s+to\s+phone|फ़ोन\s+पर\s+क्लिपबोर्ड\s+भेजो)",
    re.I,
)


@dataclass(frozen=True)
class TranscriptEntry:
    role: str  # "user" | "agent" | "system" | "phone" | "error"
    text: str
    ts: float = field(default_factory=time.time)


@dataclass
class ConfirmPrompt:
    confirm_id: str
    summary: str
    countdown_s: float = 60.0
    cmd_id: str | None = None
    created_at: float = field(default_factory=time.monotonic)

    def remaining(self, now: float | None = None) -> float:
        t = time.monotonic() if now is None else now
        return max(0.0, self.countdown_s - (t - self.created_at))

    def expired(self, now: float | None = None) -> bool:
        return self.remaining(now) <= 0.0


def _route_via_link(text: str) -> tuple[str, str, str]:
    """Route `text` through `blueair.link.route_command` when available, with safe fallback.

    Returns (target, action, command_text) where target is 'pc' or 'phone'
    and action is 'command' or 'clipboard'.
    """
    try:
        from ..link import route_command

        routed = route_command(text, local_platform="windows")
        if isinstance(routed, dict):
            target = str(routed.get("target") or "pc").lower()
            action = str(routed.get("action") or "command").lower()
            cmd = str(routed.get("command_text") or routed.get("command") or routed.get("text") or text)
        else:
            target = str(getattr(routed, "target", "pc") or "pc").lower()
            action = str(getattr(routed, "action", "command") or "command").lower()
            cmd = str(
                getattr(routed, "command_text", None)
                or getattr(routed, "command", None)
                or getattr(routed, "text", None)
                or text
            )
        if target in ("android", "mobile", "phone"):
            target = "phone"
        elif target in ("windows", "desktop", "local", "pc"):
            target = "pc"
        return target, action, cmd
    except Exception:
        cleaned = text.strip()
        if _CLIPBOARD_PHONE_PATTERN.search(cleaned):
            return "phone", "clipboard", cleaned
        if m := _PHONE_PATTERN.match(cleaned):
            return "phone", "command", m.group(1).strip()
        if m := _PC_PATTERN.match(cleaned):
            return "pc", "command", m.group(1).strip()
        return "pc", "command", cleaned


class OverlayController:
    """Testable headless state machine for the Windows Floating Overlay."""

    def __init__(
        self,
        *,
        on_send_text: Callable[[str], None] | None = None,
        on_send_phone_command: Callable[[str], None] | None = None,
        on_mode_change: Callable[[str, bool], None] | None = None,
        on_confirm_reply: Callable[[str, bool], None] | None = None,
        on_stop_all: Callable[[str], None] | None = None,
        on_ptt_start: Callable[[], None] | None = None,
        on_ptt_stop: Callable[[], None] | None = None,
        on_clipboard_sync: Callable[[str], bool] | None = None,
        get_clipboard_text: Callable[[], str] | None = None,
    ) -> None:
        self.status: str = "Listening"
        self.mode: str = "dry-run"
        self.drive_consent: bool = False
        self.pending_drive_consent: bool = False
        self.pending_confirm: ConfirmPrompt | None = None
        self.linked_device: str | None = None
        self.ptt_active: bool = False
        self.transcript: list[TranscriptEntry] = []
        self.last_error: str | None = None
        self.clipboard_text: str = ""

        self._on_send_text = on_send_text
        self._on_send_phone_command = on_send_phone_command
        self._on_mode_change = on_mode_change
        self._on_confirm_reply = on_confirm_reply
        self._on_stop_all = on_stop_all
        self._on_ptt_start = on_ptt_start
        self._on_ptt_stop = on_ptt_stop
        self._on_clipboard_sync = on_clipboard_sync
        self._get_clipboard_text = get_clipboard_text

    def set_status(self, label: str) -> None:
        self.status = label if label in VALID_STATUSES else label

    def set_linked_device(self, device_name: str | None) -> None:
        name = (device_name or "").strip()
        self.linked_device = name or None

    def status_text(self) -> str:
        if self.linked_device:
            return f"{self.status} · Linked: {self.linked_device}"
        return self.status

    def append_transcript(self, role: str, text: str) -> TranscriptEntry:
        entry = TranscriptEntry(role=role, text=text)
        self.transcript.append(entry)
        if len(self.transcript) > 200:
            del self.transcript[: len(self.transcript) - 200]
        return entry

    def request_mode_switch(self, new_mode: str) -> str:
        """Switch mode safely. Entering `drive` ALWAYS requires explicit consent first."""
        if new_mode not in VALID_MODES:
            raise ValueError(f"unsupported mode {new_mode!r}; expected one of {VALID_MODES}")
        if new_mode == "drive" and not self.drive_consent:
            self.pending_drive_consent = True
            return "consent_required"
        self.pending_drive_consent = False
        self.mode = new_mode
        if new_mode != "drive":
            self.drive_consent = False
        if self._on_mode_change:
            self._on_mode_change(self.mode, self.drive_consent)
        return "switched"

    def approve_drive_consent(self) -> None:
        self.pending_drive_consent = False
        self.drive_consent = True
        self.mode = "drive"
        self.append_transcript("system", "Drive Mode enabled (Esc x2 or Stop halts immediately).")
        if self._on_mode_change:
            self._on_mode_change("drive", True)

    def decline_drive_consent(self) -> None:
        self.pending_drive_consent = False
        self.drive_consent = False
        if self.mode == "drive":
            self.mode = "dry-run"
        self.append_transcript("system", f"Drive Mode declined; staying in {self.mode}.")
        if self._on_mode_change:
            self._on_mode_change(self.mode, False)

    def on_confirm_request(
        self,
        confirm_id: str,
        summary: str,
        countdown_s: float = 60.0,
        cmd_id: str | None = None,
        now: float | None = None,
    ) -> ConfirmPrompt:
        """Queue/show a confirmation prompt. NEVER auto-approves."""
        if self.pending_confirm is not None and self.pending_confirm.confirm_id != confirm_id:
            # Deny superseded confirmation cleanly rather than auto-approving.
            self.respond_confirm(False, confirm_id=self.pending_confirm.confirm_id)
        prompt = ConfirmPrompt(
            confirm_id=confirm_id,
            summary=summary,
            countdown_s=float(countdown_s),
            cmd_id=cmd_id,
            created_at=time.monotonic() if now is None else now,
        )
        self.pending_confirm = prompt
        self.append_transcript("system", f"Confirm required: {summary}")
        return prompt

    def respond_confirm(self, approved: bool, *, confirm_id: str | None = None) -> bool:
        prompt = self.pending_confirm
        if prompt is None:
            return False
        if confirm_id is not None and prompt.confirm_id != confirm_id:
            return False
        self.pending_confirm = None
        decision = bool(approved)
        self.append_transcript("system", f"Confirmation {'approved' if decision else 'denied'}: {prompt.summary}")
        if self._on_confirm_reply:
            self._on_confirm_reply(prompt.confirm_id, decision)
        return True

    def expire_confirm_if_needed(self, now: float | None = None) -> bool:
        if self.pending_confirm is not None and self.pending_confirm.expired(now):
            return self.respond_confirm(False, confirm_id=self.pending_confirm.confirm_id)
        return False

    def submit_text(self, raw_text: str) -> dict[str, str]:
        """Submit user command text (Hindi, Hinglish, English, or cross-device)."""
        text = (raw_text or "").strip()
        if not text:
            return {"status": "empty"}
        self.append_transcript("user", text)
        target, action, routed = _route_via_link(text)
        if action == "clipboard":
            ok = self.sync_clipboard()
            return {"status": "clipboard", "target": target, "ok": "1" if ok else "0"}
        if target == "phone":
            if not self.linked_device:
                msg = "No Android phone linked — click Link to pair first."
                self.append_transcript("error", msg)
                return {"status": "unlinked", "target": "phone", "command": routed}
            if self._on_send_phone_command:
                self._on_send_phone_command(routed)
            self.append_transcript("phone", f"→ {self.linked_device}: {routed}")
            return {"status": "routed_phone", "target": "phone", "command": routed}
        if self._on_send_text:
            self._on_send_text(routed)
        return {"status": "local", "target": "pc", "command": routed}

    def start_ptt(self) -> bool:
        if self.ptt_active:
            return False
        self.ptt_active = True
        self.set_status("Listening")
        if self._on_ptt_start:
            self._on_ptt_start()
        return True

    def stop_ptt(self) -> bool:
        if not self.ptt_active:
            return False
        self.ptt_active = False
        if self._on_ptt_stop:
            self._on_ptt_stop()
        return True

    def toggle_ptt(self) -> bool:
        if self.ptt_active:
            self.stop_ptt()
            return False
        self.start_ptt()
        return True

    def stop_all(self, reason: str = "Stop button") -> None:
        """Immediate emergency halt: deny confirmations, drop PTT, stop task/speech/link."""
        self.ptt_active = False
        self.pending_drive_consent = False
        if self.pending_confirm is not None:
            self.respond_confirm(False, confirm_id=self.pending_confirm.confirm_id)
        self.set_status("Paused")
        self.append_transcript("system", f"Stopped ({reason}).")
        if self._on_stop_all:
            self._on_stop_all(reason)

    def sync_clipboard(self, text: str | None = None) -> bool:
        fallback = self._get_clipboard_text() if self._get_clipboard_text else self.clipboard_text
        payload = text if text is not None else fallback
        if not payload:
            self.append_transcript("system", "Clipboard is empty.")
            return False
        self.clipboard_text = payload
        if self._on_clipboard_sync:
            ok = bool(self._on_clipboard_sync(payload))
            if ok:
                self.append_transcript("system", f"Synced clipboard ({len(payload)} chars) to phone.")
            else:
                self.append_transcript("error", "Clipboard sync failed (is a phone linked?).")
            return ok
        return False


class OverlayWindow:
    """Borderless dark floating pill/panel built on Tkinter."""

    def __init__(
        self,
        controller: OverlayController,
        *,
        on_open_settings: Callable[[int], None] | None = None,
        on_quit: Callable[[], None] | None = None,
    ) -> None:
        import tkinter as tk

        self.tk = tk
        self.ctrl = controller
        self._on_open_settings = on_open_settings
        self._on_quit = on_quit
        self._drag_x = 0
        self._drag_y = 0
        self._confirm_dialog: tk.Toplevel | None = None
        self._drive_dialog: tk.Toplevel | None = None
        self._rendered_transcript_len = 0

        self.root = tk.Tk()
        self.root.title("Blue Air")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=BORDER_COLOR)

        # Position near bottom-right / top-right corner nicely.
        sw = self.root.winfo_screenwidth()
        w, h = 440, 290
        x = max(24, sw - w - 32)
        y = 32
        self.root.geometry(f"{w}x{h}+{x}+{y}")

        self.card = tk.Frame(self.root, bg=BG_DARK, padx=10, pady=8)
        self.card.pack(fill="both", expand=True, padx=1, pady=1)

        self._build_header()
        self._build_mode_and_stop_bar()
        self._build_transcript()
        self._build_input_bar()

        self.root.protocol("WM_DELETE_WINDOW", self._handle_close)
        self.sync_from_controller()

    def _build_header(self) -> None:
        tk = self.tk
        bar = tk.Frame(self.card, bg=BG_DARK, cursor="fleur")
        bar.pack(fill="x", pady=(0, 6))
        bar.bind("<Button-1>", self._start_drag)
        bar.bind("<B1-Motion>", self._on_drag)

        self.status_dot = tk.Label(bar, text="●", fg=ACCENT, bg=BG_DARK, font=("Segoe UI", 10))
        self.status_dot.pack(side="left", padx=(0, 5))
        self.status_dot.bind("<Button-1>", self._start_drag)
        self.status_dot.bind("<B1-Motion>", self._on_drag)

        self.title_lbl = tk.Label(
            bar,
            text="Blue Air · Listening",
            fg=TEXT_PRIMARY,
            bg=BG_DARK,
            font=("Segoe UI", 9, "bold"),
        )
        self.title_lbl.pack(side="left")
        self.title_lbl.bind("<Button-1>", self._start_drag)
        self.title_lbl.bind("<B1-Motion>", self._on_drag)

        btn_cfg = {
            "bg": BG_SURFACE,
            "fg": TEXT_MUTED,
            "activebackground": BG_INPUT,
            "activeforeground": ACCENT,
            "relief": "flat",
            "font": ("Segoe UI", 8),
            "padx": 7,
            "pady": 2,
        }
        tk.Button(bar, text="✕", command=self._handle_close, **btn_cfg).pack(side="right", padx=(4, 0))
        tk.Button(
            bar,
            text="⚙",
            command=lambda: self._open_settings(0),
            **btn_cfg,
        ).pack(side="right", padx=(4, 0))
        self.link_btn = tk.Button(
            bar,
            text="Link",
            command=lambda: self._open_settings(3),
            **btn_cfg,
        )
        self.link_btn.pack(side="right", padx=(4, 0))

    def _build_mode_and_stop_bar(self) -> None:
        tk = self.tk
        row = tk.Frame(self.card, bg=BG_SURFACE, padx=6, pady=5)
        row.pack(fill="x", pady=(0, 6))

        self.mode_buttons: dict[str, tk.Button] = {}
        labels = {"dry-run": "Dry-Run", "guide": "Guide", "drive": "Drive"}
        for m in VALID_MODES:
            btn = tk.Button(
                row,
                text=labels[m],
                command=lambda mode_name=m: self._on_click_mode(mode_name),
                bg=BG_SURFACE,
                fg=TEXT_MUTED,
                relief="flat",
                font=("Segoe UI", 8, "bold"),
                padx=9,
                pady=3,
            )
            btn.pack(side="left", padx=(0, 4))
            self.mode_buttons[m] = btn

        self.stop_btn = tk.Button(
            row,
            text="■ STOP",
            command=lambda: self._on_click_stop(),
            bg=DANGER,
            fg=TEXT_PRIMARY,
            activebackground="#DC2626",
            activeforeground=TEXT_PRIMARY,
            relief="flat",
            font=("Segoe UI", 8, "bold"),
            padx=12,
            pady=3,
        )
        self.stop_btn.pack(side="right")

    def _build_transcript(self) -> None:
        tk = self.tk
        wrap = tk.Frame(self.card, bg=BG_SURFACE)
        wrap.pack(fill="both", expand=True, pady=(0, 6))

        self.transcript_box = tk.Text(
            wrap,
            height=6,
            bg=BG_SURFACE,
            fg=TEXT_PRIMARY,
            insertbackground=ACCENT,
            relief="flat",
            wrap="word",
            font=("Segoe UI", 9),
            padx=6,
            pady=4,
            state="disabled",
        )
        scroll = tk.Scrollbar(wrap, command=self.transcript_box.yview, bg=BG_SURFACE)
        self.transcript_box.configure(yscrollcommand=scroll.set)
        self.transcript_box.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        self.transcript_box.tag_configure("user", foreground=ACCENT)
        self.transcript_box.tag_configure("agent", foreground=TEXT_PRIMARY)
        self.transcript_box.tag_configure("phone", foreground=SUCCESS)
        self.transcript_box.tag_configure("system", foreground=TEXT_MUTED)
        self.transcript_box.tag_configure("error", foreground=WARNING)

    def _build_input_bar(self) -> None:
        tk = self.tk
        row = tk.Frame(self.card, bg=BG_DARK)
        row.pack(fill="x")

        self.ptt_btn = tk.Button(
            row,
            text="🎤 PTT",
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            activebackground=ACCENT,
            activeforeground=BG_DARK,
            relief="flat",
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=5,
            command=self._on_toggle_ptt,
        )
        self.ptt_btn.pack(side="left", padx=(0, 5))

        self.entry_var = tk.StringVar()
        self.entry = tk.Entry(
            row,
            textvariable=self.entry_var,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=ACCENT,
            relief="flat",
            font=("Segoe UI", 9),
        )
        self.entry.pack(side="left", fill="x", expand=True, ipady=5)
        self.entry.bind("<Return>", self._on_submit_entry)

        tk.Button(
            row,
            text="Send",
            command=self._on_submit_entry,
            bg=ACCENT,
            fg=BG_DARK,
            activebackground="#7DD3FC",
            activeforeground=BG_DARK,
            relief="flat",
            font=("Segoe UI", 8, "bold"),
            padx=10,
            pady=5,
        ).pack(side="left", padx=(5, 4))

        tk.Button(
            row,
            text="Clip",
            command=self._on_sync_clipboard,
            bg=BG_SURFACE,
            fg=TEXT_MUTED,
            activebackground=BG_INPUT,
            activeforeground=ACCENT,
            relief="flat",
            font=("Segoe UI", 8),
            padx=7,
            pady=5,
        ).pack(side="left")

    def _start_drag(self, event) -> None:
        self._drag_x = event.x_root - self.root.winfo_x()
        self._drag_y = event.y_root - self.root.winfo_y()

    def _on_drag(self, event) -> None:
        x = event.x_root - self._drag_x
        y = event.y_root - self._drag_y
        self.root.geometry(f"+{x}+{y}")

    def _open_settings(self, tab: int) -> None:
        if self._on_open_settings:
            self._on_open_settings(tab)

    def _on_click_mode(self, mode_name: str) -> None:
        res = self.ctrl.request_mode_switch(mode_name)
        if res == "consent_required":
            self._show_drive_consent_modal()
        self.sync_from_controller()

    def _show_drive_consent_modal(self) -> None:
        if self._drive_dialog is not None:
            try:
                self._drive_dialog.lift()
                return
            except Exception:
                self._drive_dialog = None
        tk = self.tk
        dlg = tk.Toplevel(self.root)
        dlg.title("Enable Drive Mode?")
        dlg.configure(bg=BG_DARK)
        dlg.attributes("-topmost", True)
        dlg.geometry("390x210")
        dlg.resizable(False, False)
        dlg.grab_set()

        tk.Label(
            dlg,
            text="Drive Mode Consent",
            fg=WARNING,
            bg=BG_DARK,
            font=("Segoe UI", 11, "bold"),
        ).pack(anchor="w", padx=16, pady=(14, 6))
        tk.Label(
            dlg,
            text=(
                "Drive Mode grants Blue Air real mouse and keyboard control on this PC.\n\n"
                "High-risk actions still ask for confirmation. Press Esc twice or click "
                "STOP at any time to halt immediately."
            ),
            fg=TEXT_PRIMARY,
            bg=BG_DARK,
            wraplength=356,
            justify="left",
            font=("Segoe UI", 9),
        ).pack(anchor="w", padx=16, pady=(0, 14))

        btns = tk.Frame(dlg, bg=BG_DARK)
        btns.pack(fill="x", padx=16, pady=(0, 12))

        def cancel():
            self.ctrl.decline_drive_consent()
            self._drive_dialog = None
            dlg.destroy()
            self.sync_from_controller()

        def approve():
            self.ctrl.approve_drive_consent()
            self._drive_dialog = None
            dlg.destroy()
            self.sync_from_controller()

        dlg.protocol("WM_DELETE_WINDOW", cancel)
        tk.Button(
            btns,
            text="Cancel",
            command=cancel,
            bg=BG_SURFACE,
            fg=TEXT_PRIMARY,
            relief="flat",
            padx=14,
            pady=6,
        ).pack(side="right", padx=(8, 0))
        tk.Button(
            btns,
            text="Enable Drive Mode",
            command=approve,
            bg=WARNING,
            fg=BG_DARK,
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=14,
            pady=6,
        ).pack(side="right")
        self._drive_dialog = dlg

    def _show_confirm_modal(self, prompt: ConfirmPrompt) -> None:
        if self._confirm_dialog is not None:
            try:
                self._confirm_dialog.destroy()
            except Exception:
                pass
        tk = self.tk
        dlg = tk.Toplevel(self.root)
        dlg.title("Blue Air Action Confirmation")
        dlg.configure(bg=BG_DARK)
        dlg.attributes("-topmost", True)
        dlg.geometry("390x195")
        dlg.resizable(False, False)
        dlg.grab_set()

        tk.Label(
            dlg,
            text="Confirm Action",
            fg=ACCENT,
            bg=BG_DARK,
            font=("Segoe UI", 11, "bold"),
        ).pack(anchor="w", padx=16, pady=(14, 6))
        tk.Label(
            dlg,
            text=prompt.summary,
            fg=TEXT_PRIMARY,
            bg=BG_DARK,
            wraplength=356,
            justify="left",
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w", padx=16, pady=(0, 8))
        countdown_lbl = tk.Label(
            dlg,
            text=f"Timeout denies in {int(prompt.remaining())}s",
            fg=TEXT_MUTED,
            bg=BG_DARK,
            font=("Segoe UI", 8),
        )
        countdown_lbl.pack(anchor="w", padx=16, pady=(0, 12))

        btns = tk.Frame(dlg, bg=BG_DARK)
        btns.pack(fill="x", padx=16)

        def reply(ok: bool) -> None:
            self.ctrl.respond_confirm(ok, confirm_id=prompt.confirm_id)
            self._confirm_dialog = None
            try:
                dlg.destroy()
            except Exception:
                pass
            self.sync_from_controller()

        dlg.protocol("WM_DELETE_WINDOW", lambda: reply(False))
        tk.Button(
            btns,
            text="Deny",
            command=lambda: reply(False),
            bg=DANGER,
            fg=TEXT_PRIMARY,
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=16,
            pady=6,
        ).pack(side="right", padx=(8, 0))
        tk.Button(
            btns,
            text="Approve",
            command=lambda: reply(True),
            bg=SUCCESS,
            fg=BG_DARK,
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=16,
            pady=6,
        ).pack(side="right")

        def tick() -> None:
            if self.ctrl.pending_confirm is not prompt:
                try:
                    dlg.destroy()
                except Exception:
                    pass
                return
            rem = prompt.remaining()
            if rem <= 0:
                reply(False)
                return
            countdown_lbl.configure(text=f"Timeout denies in {int(rem)}s")
            dlg.after(500, tick)

        self._confirm_dialog = dlg
        dlg.after(500, tick)

    def _on_click_stop(self) -> None:
        self.ctrl.stop_all("Stop button")
        self.sync_from_controller()

    def _on_toggle_ptt(self) -> None:
        self.ctrl.toggle_ptt()
        self.sync_from_controller()

    def _on_submit_entry(self, _event=None) -> None:
        text = self.entry_var.get()
        if not text.strip():
            return
        self.entry_var.set("")
        self.ctrl.submit_text(text)
        self.sync_from_controller()

    def _on_sync_clipboard(self) -> None:
        try:
            clip = self.root.clipboard_get()
        except Exception:
            clip = ""
        self.ctrl.sync_clipboard(clip)
        self.sync_from_controller()

    def _handle_close(self) -> None:
        if self._on_quit:
            self._on_quit()
        try:
            self.root.destroy()
        except Exception:
            pass

    def sync_from_controller(self) -> None:
        dot_color = {
            "Listening": ACCENT,
            "Thinking": WARNING,
            "Working": SUCCESS,
            "Paused": DANGER,
        }.get(self.ctrl.status, TEXT_MUTED)
        self.status_dot.configure(fg=dot_color)
        self.title_lbl.configure(text=f"Blue Air · {self.ctrl.status_text()}")

        if self.ctrl.linked_device:
            self.link_btn.configure(text=f"Linked: {self.ctrl.linked_device[:12]}", fg=SUCCESS)
        else:
            self.link_btn.configure(text="Link", fg=TEXT_MUTED)

        for m, btn in self.mode_buttons.items():
            active = m == self.ctrl.mode
            btn.configure(
                bg=ACCENT if (active and m != "drive") else (WARNING if active else BG_SURFACE),
                fg=BG_DARK if active else TEXT_MUTED,
            )

        if self.ctrl.ptt_active:
            self.ptt_btn.configure(text="● Recording", bg=DANGER, fg=TEXT_PRIMARY)
        else:
            self.ptt_btn.configure(text="🎤 PTT", bg=BG_INPUT, fg=TEXT_PRIMARY)

        # Append any new transcript entries.
        total = len(self.ctrl.transcript)
        if total < self._rendered_transcript_len:
            self.transcript_box.configure(state="normal")
            self.transcript_box.delete("1.0", "end")
            self._rendered_transcript_len = 0
        if total > self._rendered_transcript_len:
            self.transcript_box.configure(state="normal")
            for entry in self.ctrl.transcript[self._rendered_transcript_len :]:
                prefix = {
                    "user": "You: ",
                    "agent": "Blue Air: ",
                    "phone": "Phone: ",
                    "error": "Warning: ",
                    "system": "• ",
                }.get(entry.role, "")
                self.transcript_box.insert("end", prefix + entry.text + "\n", entry.role)
            self._rendered_transcript_len = total
            self.transcript_box.see("end")
            self.transcript_box.configure(state="disabled")

        if self.ctrl.pending_confirm is not None and self._confirm_dialog is None:
            self._show_confirm_modal(self.ctrl.pending_confirm)
