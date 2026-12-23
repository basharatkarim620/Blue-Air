"""Blue Air Link wire constants, event names, and pairing URI helpers."""

from __future__ import annotations

import json
import secrets
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

DEFAULT_LINK_PORT = 8766
DEFAULT_DISCOVERY_PORT = 8767
LINK_WS_PATH = "/v1/link"
MDNS_SERVICE_TYPE = "_blueair._tcp.local."

LINK_EVENTS = (
    "link.pair",
    "link.paired",
    "link.hello",
    "link.command",
    "link.result",
    "link.context",
    "link.clipboard",
    "link.status",
    "link.stop",
    "link.ping",
    "link.pong",
)


def generate_pin() -> str:
    """Return a cryptographically random 6-digit pairing PIN."""
    return f"{secrets.randbelow(1_000_000):06d}"


def generate_device_id(prefix: str = "blueair") -> str:
    """Return a compact random device identifier suitable for LAN pairing."""
    return f"{prefix}-{secrets.token_hex(6)}"


def build_link_frame(event_type: str, **payload: Any) -> dict[str, Any]:
    """Construct a Link protocol message envelope."""
    return {"type": event_type, **payload}


@dataclass(frozen=True)
class PairingInfo:
    """Endpoint and 6-digit PIN metadata for QR/URI pairing over Blue Air Link."""

    host: str
    port: int = DEFAULT_LINK_PORT
    pin: str = ""
    device_id: str = ""
    device_name: str = ""
    relay_url: str = ""

    def to_uri(self) -> str:
        """Encode pairing parameters as a ``blueair://pair?...`` URI."""
        params: list[tuple[str, str]] = [
            ("host", self.host),
            ("port", str(int(self.port))),
            ("pin", self.pin),
            ("id", self.device_id),
            ("name", self.device_name),
        ]
        if self.relay_url:
            params.append(("relay", self.relay_url))
        return "blueair://pair?" + urlencode(params)

    def to_qr_payload(self) -> str:
        """Encode pairing details (including canonical URI) for QR scanning."""
        payload: dict[str, Any] = {
            "v": 1,
            "uri": self.to_uri(),
            "host": self.host,
            "port": int(self.port),
            "pin": self.pin,
            "id": self.device_id,
            "name": self.device_name,
        }
        if self.relay_url:
            payload["relay"] = self.relay_url
        return json.dumps(payload, separators=(",", ":"))

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict representation."""
        return asdict(self)

    @classmethod
    def from_uri(cls, raw: str) -> PairingInfo:
        """Parse a ``blueair://pair?...`` URI or JSON QR payload back into PairingInfo."""
        text = (raw or "").strip()
        if text.startswith("{"):
            data = json.loads(text)
            if isinstance(data, dict) and data.get("uri") and not data.get("host"):
                return cls.from_uri(str(data["uri"]))
            return cls(
                host=str(data.get("host", "")),
                port=int(data.get("port", DEFAULT_LINK_PORT)),
                pin=str(data.get("pin", "")),
                device_id=str(data.get("id", data.get("device_id", ""))),
                device_name=str(data.get("name", data.get("device_name", ""))),
                relay_url=str(data.get("relay", data.get("relay_url", ""))),
            )
        parsed = urlparse(text)
        if parsed.scheme != "blueair" or parsed.netloc != "pair":
            raise ValueError(f"Invalid Blue Air pairing URI: {raw!r}")
        qs = parse_qs(parsed.query, keep_blank_values=True)
        port_raw = (qs.get("port") or [str(DEFAULT_LINK_PORT)])[0]
        return cls(
            host=(qs.get("host") or [""])[0],
            port=int(port_raw),
            pin=(qs.get("pin") or [""])[0],
            device_id=(qs.get("id") or qs.get("device_id") or [""])[0],
            device_name=(qs.get("name") or qs.get("device_name") or [""])[0],
            relay_url=(qs.get("relay") or qs.get("relay_url") or [""])[0],
        )


def parse_pairing_uri(raw: str) -> PairingInfo:
    """Parse a ``blueair://pair?...`` URI or JSON QR payload into a PairingInfo."""
    return PairingInfo.from_uri(raw)


__all__ = [
    "DEFAULT_DISCOVERY_PORT",
    "DEFAULT_LINK_PORT",
    "LINK_EVENTS",
    "LINK_WS_PATH",
    "MDNS_SERVICE_TYPE",
    "PairingInfo",
    "build_link_frame",
    "generate_device_id",
    "generate_pin",
    "parse_pairing_uri",
]
