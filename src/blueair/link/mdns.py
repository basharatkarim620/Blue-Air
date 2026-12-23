"""Pure-Python UDP multicast DNS (_blueair._tcp.local.) and LAN discovery responder."""

from __future__ import annotations

import json
import logging
import socket
import struct
import threading
import time
from typing import Any

from .protocol import DEFAULT_DISCOVERY_PORT, DEFAULT_LINK_PORT, MDNS_SERVICE_TYPE

log = logging.getLogger("blueair.link.mdns")

MDNS_GROUP = "224.0.0.251"
MDNS_PORT = 5353
DISCOVER_MAGIC = b"BLUEAIR_DISCOVER"


def _local_ipv4() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except OSError:
        try:
            ip = socket.gethostbyname(socket.gethostname())
            if ip and not ip.startswith("127."):
                return ip
        except OSError:
            pass
    return "127.0.0.1"


def encode_dns_name(name: str) -> bytes:
    """Encode a dotted DNS domain name into wire-format labels."""
    parts = [p for p in name.rstrip(".").split(".") if p]
    out = bytearray()
    for part in parts:
        raw = part.encode("utf-8")[:63]
        out.append(len(raw))
        out.extend(raw)
    out.append(0)
    return bytes(out)


def decode_dns_questions(packet: bytes) -> list[tuple[str, int, int]]:
    """Decode DNS question names, qtypes, and qclasses from a DNS packet."""
    if len(packet) < 12:
        return []
    qdcount = struct.unpack("!H", packet[4:6])[0]
    offset = 12
    questions: list[tuple[str, int, int]] = []
    for _ in range(qdcount):
        labels: list[str] = []
        jumped = False
        next_offset = offset
        seen_pointers: set[int] = set()
        while offset < len(packet):
            length = packet[offset]
            if length == 0:
                offset += 1
                break
            if (length & 0xC0) == 0xC0:
                if offset + 1 >= len(packet):
                    return questions
                ptr = ((length & 0x3F) << 8) | packet[offset + 1]
                if ptr in seen_pointers or ptr >= len(packet):
                    return questions
                seen_pointers.add(ptr)
                if not jumped:
                    next_offset = offset + 2
                    jumped = True
                offset = ptr
                continue
            offset += 1
            if offset + length > len(packet):
                return questions
            labels.append(packet[offset : offset + length].decode("utf-8", errors="replace"))
            offset += length
        if jumped:
            offset = next_offset
        if offset + 4 > len(packet):
            break
        qtype, qclass = struct.unpack("!HH", packet[offset : offset + 4])
        offset += 4
        questions.append((".".join(labels) + ".", qtype, qclass))
    return questions


def build_mdns_query(service_type: str = MDNS_SERVICE_TYPE) -> bytes:
    """Build a minimal mDNS PTR query packet for tests and active browsing."""
    header = struct.pack("!HHHHHH", 0, 0, 1, 0, 0, 0)
    question = encode_dns_name(service_type) + struct.pack("!HH", 12, 1)
    return header + question


def build_mdns_response(
    *,
    service_type: str,
    instance_name: str,
    host_name: str,
    port: int,
    ip: str,
    txt_records: dict[str, str],
    ttl: int = 120,
) -> bytes:
    """Construct a standard mDNS response containing PTR, SRV, TXT, and A records."""
    full_instance = f"{instance_name}.{service_type.rstrip('.')}."
    local_host = f"{host_name.rstrip('.')}.local."

    def _rr(name: str, rtype: int, rclass: int, rdata: bytes) -> bytes:
        return encode_dns_name(name) + struct.pack("!HHIH", rtype, rclass, ttl, len(rdata)) + rdata

    ptr_rdata = encode_dns_name(full_instance)
    srv_rdata = struct.pack("!HHH", 0, 0, int(port)) + encode_dns_name(local_host)
    txt_buf = bytearray()
    for k, v in txt_records.items():
        entry = f"{k}={v}".encode("utf-8")[:255]
        txt_buf.append(len(entry))
        txt_buf.extend(entry)
    if not txt_buf:
        txt_buf.append(0)
    try:
        a_rdata = socket.inet_aton(ip)
    except OSError:
        a_rdata = socket.inet_aton("127.0.0.1")

    records = (
        _rr(service_type, 12, 0x0001, ptr_rdata),  # PTR
        _rr(full_instance, 33, 0x8001, srv_rdata),  # SRV (cache-flush)
        _rr(full_instance, 16, 0x8001, bytes(txt_buf)),  # TXT (cache-flush)
        _rr(local_host, 1, 0x8001, a_rdata),  # A (cache-flush)
    )
    header = struct.pack("!HHHHHH", 0, 0x8400, 0, len(records), 0, 0)
    return header + b"".join(records)


class MDNSAdvertiser:
    """Advertises Blue Air Link via mDNS (224.0.0.251:5353) and UDP LAN discovery (8767)."""

    def __init__(
        self,
        *,
        device_id: str,
        device_name: str,
        port: int = DEFAULT_LINK_PORT,
        host: str = "",
        platform: str = "windows",
        service_type: str = MDNS_SERVICE_TYPE,
        mdns_port: int = MDNS_PORT,
        discovery_port: int = DEFAULT_DISCOVERY_PORT,
        bind_host: str = "0.0.0.0",
        enable_multicast: bool = True,
        enable_discovery: bool = True,
    ) -> None:
        self.device_id = device_id
        self.device_name = device_name or socket.gethostname()
        self.port = int(port)
        self.host = host or _local_ipv4()
        self.platform = platform
        self.service_type = service_type if service_type.endswith(".") else service_type + "."
        self.mdns_port = int(mdns_port)
        self.discovery_port = int(discovery_port)
        self.bind_host = bind_host
        self.enable_multicast = enable_multicast
        self.enable_discovery = enable_discovery

        self._stop_event = threading.Event()
        self._threads: list[threading.Thread] = []
        self._mdns_sock: socket.socket | None = None
        self._disc_sock: socket.socket | None = None
        self.bound_discovery_port: int | None = None

    @property
    def is_running(self) -> bool:
        return not self._stop_event.is_set() and any(t.is_alive() for t in self._threads)

    def announcement_payload(self) -> dict[str, Any]:
        return {
            "type": "blueair.link.announce",
            "service": self.service_type,
            "device_id": self.device_id,
            "device_name": self.device_name,
            "host": self.host,
            "port": self.port,
            "platform": self.platform,
            "version": "1",
        }

    def mdns_packet(self) -> bytes:
        safe_host = "".join(ch if ch.isalnum() or ch == "-" else "-" for ch in self.device_name).strip("-") or "blueair"
        return build_mdns_response(
            service_type=self.service_type,
            instance_name=f"{self.device_name} ({self.device_id})",
            host_name=safe_host,
            port=self.port,
            ip=self.host,
            txt_records={
                "id": self.device_id,
                "name": self.device_name,
                "port": str(self.port),
                "platform": self.platform,
                "v": "1",
            },
        )

    def start(self) -> None:
        if self.is_running:
            return
        self._stop_event.clear()
        self._threads.clear()

        if self.enable_discovery:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                sock.bind((self.bind_host, self.discovery_port))
                sock.settimeout(0.25)
                self._disc_sock = sock
                self.bound_discovery_port = sock.getsockname()[1]
                t = threading.Thread(target=self._discovery_loop, name="blueair-link-discover", daemon=True)
                t.start()
                self._threads.append(t)
            except OSError as exc:
                log.warning("UDP LAN discovery responder disabled: %s", exc)

        if self.enable_multicast:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                if hasattr(socket, "SO_REUSEPORT"):
                    try:
                        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                    except OSError:
                        pass
                sock.bind(("", self.mdns_port))
                mreq = struct.pack("4s4s", socket.inet_aton(MDNS_GROUP), socket.inet_aton("0.0.0.0"))
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
                sock.settimeout(0.25)
                self._mdns_sock = sock
                t = threading.Thread(target=self._mdns_loop, name="blueair-link-mdns", daemon=True)
                t.start()
                self._threads.append(t)
            except OSError as exc:
                log.warning("mDNS responder unavailable: %s", exc)

    def _discovery_loop(self) -> None:
        sock = self._disc_sock
        if sock is None:
            return
        reply_bytes = json.dumps(self.announcement_payload(), separators=(",", ":")).encode("utf-8")
        while not self._stop_event.is_set():
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            if not data:
                continue
            if DISCOVER_MAGIC in data or b'"link.discover"' in data or b'"blueair.discover"' in data:
                try:
                    sock.sendto(reply_bytes, addr)
                except OSError:
                    pass

    def _mdns_loop(self) -> None:
        sock = self._mdns_sock
        if sock is None:
            return
        response_bytes = self.mdns_packet()
        target = self.service_type.lower()
        while not self._stop_event.is_set():
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            if len(data) < 12:
                continue
            flags = struct.unpack("!H", data[2:4])[0]
            if flags & 0x8000:
                continue  # Ignore responses, handle queries only
            questions = decode_dns_questions(data)
            if any(qname.lower() in {target, "_services._dns-sd._udp.local."} for qname, _, _ in questions):
                try:
                    sock.sendto(response_bytes, (MDNS_GROUP, self.mdns_port))
                    sock.sendto(response_bytes, addr)
                except OSError:
                    pass

    def stop(self) -> None:
        self._stop_event.set()
        for sock in (self._disc_sock, self._mdns_sock):
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
        self._disc_sock = None
        self._mdns_sock = None
        for t in self._threads:
            t.join(timeout=1.0)
        self._threads.clear()


def discover_lan(
    *,
    timeout: float = 1.0,
    port: int = DEFAULT_DISCOVERY_PORT,
    target_host: str = "255.255.255.255",
) -> list[dict[str, Any]]:
    """Broadcast or probe UDP LAN discovery and collect Blue Air Link peer responses."""
    results: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.15)
        sock.sendto(DISCOVER_MAGIC, (target_host, int(port)))
        deadline = time.monotonic() + float(timeout)
        while time.monotonic() < deadline:
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                payload = json.loads(data.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if not isinstance(payload, dict) or payload.get("type") != "blueair.link.announce":
                continue
            payload.setdefault("remote_addr", addr[0])
            dev_id = str(payload.get("device_id", addr[0]))
            if dev_id not in seen_ids:
                seen_ids.add(dev_id)
                results.append(payload)
    return results


__all__ = [
    "DISCOVER_MAGIC",
    "MDNSAdvertiser",
    "MDNS_GROUP",
    "MDNS_PORT",
    "build_mdns_query",
    "build_mdns_response",
    "decode_dns_questions",
    "discover_lan",
    "encode_dns_name",
]
