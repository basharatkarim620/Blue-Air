"""Cross-device intent routing for Blue Air Link (PC <-> Android phone)."""

from __future__ import annotations

import re
from dataclasses import dataclass

_PHONE_CLIPBOARD_PATTERNS = (
    re.compile(
        r"^(?:please\s+)?(?:send|push|copy|share|bhejo|bhej\s+do|भेजो)\s+(?:my\s+)?(?:clipboard|क्लिपबोर्ड)\s+"
        r"(?:to\s+(?:the\s+|my\s+)?phone|phone\s+(?:pe|par|ko|mein)|फोन\s+(?:पर|को|में)|फ़ोन\s+(?:पर|को|में))$",
        re.I,
    ),
    re.compile(
        r"^(?:(?:my\s+)?phone\s+(?:pe|par|ko|mein)|on\s+(?:my\s+)?phone|फोन\s+(?:पर|को|में)|फ़ोन\s+(?:पर|को|में))\s+"
        r"(?:clipboard|क्लिपबोर्ड)\s+(?:bhejo|bhej\s+do|send\s+karo|भेजो)$",
        re.I,
    ),
)

_PC_CLIPBOARD_PATTERNS = (
    re.compile(
        r"^(?:please\s+)?(?:send|push|copy|share|bhejo|bhej\s+do|भेजो)\s+(?:my\s+)?(?:clipboard|क्लिपबोर्ड)\s+"
        r"(?:to\s+(?:the\s+|my\s+)?(?:pc|laptop|desktop|computer)|(?:pc|laptop|desktop|computer)\s+(?:pe|par|ko|mein)|"
        r"(?:पीसी|कंप्यूटर|लैपटॉप)\s+(?:पर|को|में))$",
        re.I,
    ),
    re.compile(
        r"^(?:(?:my\s+)?(?:pc|laptop|desktop|computer)\s+(?:pe|par|ko|mein)|on\s+(?:my\s+|the\s+)?(?:pc|laptop|desktop|computer)|"
        r"(?:पीसी|कंप्यूटर|लैपटॉप)\s+(?:पर|को|में))\s+(?:clipboard|क्लिपबोर्ड)\s+(?:bhejo|bhej\s+do|send\s+karo|भेजो)$",
        re.I,
    ),
)

_PC_LEAD_RE = re.compile(
    r"^(?:on\s+(?:my\s+|the\s+)?(?:pc|windows(?:\s+pc)?|laptop|desktop|computer)"
    r"|(?:mere\s+|apne\s+)?(?:pc|laptop|desktop|computer)\s+(?:pe|par|mein|me)"
    r"|(?:मेरे\s+|अपने\s+)?(?:पीसी|कंप्यूटर|लैपटॉप)\s+(?:पर|में))"
    r"(?:[,:\s-]+(.+))?$",
    re.I,
)

_PC_TRAIL_RE = re.compile(
    r"^(.+?)\s+(?:on\s+(?:my\s+|the\s+)?(?:pc|windows(?:\s+pc)?|laptop|desktop|computer)"
    r"|(?:mere\s+|apne\s+)?(?:pc|laptop|desktop|computer)\s+(?:pe|par|mein|me)"
    r"|(?:पीसी|कंप्यूटर|लैपटॉप)\s+(?:पर|में))$",
    re.I,
)

_PHONE_LEAD_RE = re.compile(
    r"^(?:on\s+(?:my\s+|the\s+)?(?:phone|android(?:\s+phone)?|mobile)"
    r"|(?:mere\s+|apne\s+)?(?:phone|mobile)\s+(?:pe|par|mein|me)"
    r"|(?:मेरे\s+|अपने\s+)?(?:फोन|फ़ोन|मोबाइल)\s+(?:पर|में))"
    r"(?:[,:\s-]+(.+))?$",
    re.I,
)

_PHONE_TRAIL_RE = re.compile(
    r"^(.+?)\s+(?:on\s+(?:my\s+|the\s+)?(?:phone|android(?:\s+phone)?|mobile)"
    r"|(?:mere\s+|apne\s+)?(?:phone|mobile)\s+(?:pe|par|mein|me)"
    r"|(?:फोन|फ़ोन|मोबाइल)\s+(?:पर|में))$",
    re.I,
)


@dataclass(frozen=True)
class RouteDecision:
    """Routing decision for a spoken or typed Blue Air Link instruction."""

    target: str  # "pc" | "phone"
    action: str  # "command" | "clipboard"
    command_text: str
    clipboard_target: str | None = None
    remote: bool = False
    matched_phrase: str = ""


def _local_kind(local_platform: str | None) -> str:
    plat = (local_platform or "windows").strip().lower()
    if plat in {"android", "ios", "phone", "mobile"} or "android" in plat:
        return "phone"
    return "pc"


def route_command(text: str, local_platform: str = "windows") -> RouteDecision:
    """Determine whether `text` targets the PC, Phone, or local device clipboard."""
    raw = (text or "").strip()
    cleaned = raw.rstrip(".!।").strip()
    local = _local_kind(local_platform)

    for rx in _PHONE_CLIPBOARD_PATTERNS:
        if rx.match(cleaned):
            return RouteDecision(
                target="phone",
                action="clipboard",
                command_text="",
                clipboard_target="phone",
                remote=(local != "phone"),
                matched_phrase=raw,
            )

    for rx in _PC_CLIPBOARD_PATTERNS:
        if rx.match(cleaned):
            return RouteDecision(
                target="pc",
                action="clipboard",
                command_text="",
                clipboard_target="pc",
                remote=(local != "pc"),
                matched_phrase=raw,
            )

    for rx, target in (
        (_PC_LEAD_RE, "pc"),
        (_PC_TRAIL_RE, "pc"),
        (_PHONE_LEAD_RE, "phone"),
        (_PHONE_TRAIL_RE, "phone"),
    ):
        m = rx.match(cleaned)
        if m:
            cmd = (m.group(1) or "").strip()
            return RouteDecision(
                target=target,
                action="command",
                command_text=cmd,
                clipboard_target=None,
                remote=(local != target),
                matched_phrase=raw,
            )

    return RouteDecision(
        target=local,
        action="command",
        command_text=raw,
        clipboard_target=None,
        remote=False,
        matched_phrase="",
    )


__all__ = ["RouteDecision", "route_command"]
