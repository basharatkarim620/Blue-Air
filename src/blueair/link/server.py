"""Blue Air Link WebSocket server (/v1/link) and optional remote relay bridge."""

from __future__ import annotations

import asyncio
import hmac
import inspect
import json
import logging
import secrets
import socket
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Any

import websockets
from websockets.datastructures import Headers
from websockets.http11 import Response

from .mdns import MDNSAdvertiser, _local_ipv4
from .protocol import (
    DEFAULT_DISCOVERY_PORT,
    DEFAULT_LINK_PORT,
    LINK_WS_PATH,
    PairingInfo,
    build_link_frame,
    generate_device_id,
    generate_pin,
)
from .router import route_command

log = logging.getLogger("blueair.link.server")


@dataclass
class LinkPeer:
    """Authenticated connected peer session on Blue Air Link."""

    peer_id: str
    device_id: str
    device_name: str
    platform: str
    session_token: str
    ws: Any
    connected_at: float = field(default_factory=time.time)
    last_context: dict[str, Any] = field(default_factory=dict)


class _RateLimiter:
    def __init__(self, max_attempts: int = 5, window_s: float = 60.0) -> None:
        self.max_attempts = max(1, int(max_attempts))
        self.window_s = max(1.0, float(window_s))
        self._failures: dict[str, deque[float]] = {}

    def is_limited(self, key: str, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        q = self._failures.get(key)
        if not q:
            return False
        while q and (t - q[0]) > self.window_s:
            q.popleft()
        return len(q) >= self.max_attempts

    def record_failure(self, key: str, now: float | None = None) -> None:
        t = time.monotonic() if now is None else now
        q = self._failures.setdefault(key, deque())
        while q and (t - q[0]) > self.window_s:
            q.popleft()
        q.append(t)

    def reset(self, key: str) -> None:
        self._failures.pop(key, None)


CommandHandler = Callable[[dict[str, Any], LinkPeer], Awaitable[dict[str, Any] | None] | dict[str, Any] | None]
EventCallback = Callable[[dict[str, Any], LinkPeer], Awaitable[Any] | Any]


async def _maybe_await(res: Any) -> Any:
    if inspect.isawaitable(res):
        return await res
    return res


async def _invoke_cb(fn: Callable[..., Any] | None, *args: Any) -> Any:
    """Invoke a callback flexibly with 0..len(args) positional parameters."""
    if fn is None:
        return None
    try:
        sig = inspect.signature(fn)
        params = list(sig.parameters.values())
        if any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params):
            return await _maybe_await(fn(*args))
        pos_count = sum(
            1
            for p in params
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        )
        return await _maybe_await(fn(*args[:pos_count]))
    except (TypeError, ValueError):
        return await _maybe_await(fn(*args))


class LinkServer:
    """WebSocket + LAN/relay coordinator for paired PC and Android devices."""

    def __init__(
        self,
        *,
        host: str = "0.0.0.0",
        port: int = DEFAULT_LINK_PORT,
        pin: str = "",
        device_id: str = "",
        device_name: str = "",
        platform: str = "windows",
        relay_url: str = "",
        enable_mdns: bool = False,
        discovery_port: int = DEFAULT_DISCOVERY_PORT,
        max_pin_attempts: int = 5,
        lock_window_s: float = 60.0,
        on_command: CommandHandler | None = None,
        on_clipboard: EventCallback | None = None,
        on_context: EventCallback | None = None,
        on_stop: EventCallback | None = None,
        on_paired: EventCallback | None = None,
        on_disconnected: EventCallback | None = None,
        ping_interval: float | None = 20.0,
        ping_timeout: float | None = 20.0,
    ) -> None:
        self.host = host
        self.port = int(port)
        self.pin = pin or generate_pin()
        self.device_id = device_id or generate_device_id()
        self.device_name = device_name or socket.gethostname()
        self.platform = platform
        self.relay_url = relay_url
        self.enable_mdns = enable_mdns
        self.discovery_port = int(discovery_port)

        self.on_command = on_command
        self.on_clipboard = on_clipboard
        self.on_context = on_context
        self.on_stop = on_stop
        self.on_paired = on_paired
        self.on_disconnected = on_disconnected
        self.ping_interval = ping_interval
        self.ping_timeout = ping_timeout

        self._rate_limiter = _RateLimiter(max_attempts=max_pin_attempts, window_s=lock_window_s)
        self._tokens: dict[str, dict[str, str]] = {}  # session_token -> peer metadata
        self._peers: dict[str, LinkPeer] = {}  # peer_id -> LinkPeer
        self._pending_results: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self.last_clipboard: dict[str, Any] | None = None
        self.last_context: dict[str, Any] = {}

        self._server: Any = None
        self._mdns: MDNSAdvertiser | None = None
        self._relay_task: asyncio.Task[None] | None = None
        self._relay_ws: Any = None
        self._closed = False
        self.bound_port: int = self.port

    @property
    def pairing_info(self) -> PairingInfo:
        public_host = _local_ipv4() if self.host in {"0.0.0.0", "::", ""} else self.host
        return PairingInfo(
            host=public_host,
            port=self.bound_port or self.port,
            pin=self.pin,
            device_id=self.device_id,
            device_name=self.device_name,
            relay_url=self.relay_url,
        )

    def peer_count(self) -> int:
        return len(self._peers)

    def list_peers(self) -> list[dict[str, Any]]:
        return [
            {
                "peer_id": p.peer_id,
                "device_id": p.device_id,
                "device_name": p.device_name,
                "platform": p.platform,
                "connected_at": p.connected_at,
                "last_context": dict(p.last_context),
            }
            for p in self._peers.values()
        ]

    async def start(self) -> PairingInfo:
        if self._server is not None:
            return self.pairing_info
        self._closed = False
        self._server = await websockets.serve(
            self._handle_ws,
            self.host,
            self.port,
            process_request=self._process_http_request,
            ping_interval=self.ping_interval,
            ping_timeout=self.ping_timeout,
        )
        sockets = getattr(self._server, "sockets", None) or []
        if sockets:
            try:
                self.bound_port = int(sockets[0].getsockname()[1])
            except OSError:
                pass
        if self.enable_mdns:
            self._mdns = MDNSAdvertiser(
                device_id=self.device_id,
                device_name=self.device_name,
                port=self.bound_port,
                host=self.pairing_info.host,
                platform=self.platform,
                discovery_port=self.discovery_port,
            )
            self._mdns.start()
        if self.relay_url:
            self._relay_task = asyncio.create_task(self._relay_loop())
        return self.pairing_info

    async def stop(self) -> None:
        self._closed = True
        if self._relay_task is not None and not self._relay_task.done():
            self._relay_task.cancel()
            await asyncio.gather(self._relay_task, return_exceptions=True)
        self._relay_task = None
        if self._relay_ws is not None:
            try:
                await self._relay_ws.close()
            except Exception:  # noqa: BLE001
                pass
            self._relay_ws = None

        for fut in list(self._pending_results.values()):
            if not fut.done():
                fut.cancel()
        self._pending_results.clear()

        for peer in list(self._peers.values()):
            try:
                await peer.ws.close()
            except Exception:  # noqa: BLE001
                pass
        self._peers.clear()

        if self._mdns is not None:
            self._mdns.stop()
            self._mdns = None

        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def close(self) -> None:
        await self.stop()

    def _process_http_request(self, connection: Any, request: Any) -> Response | None:
        path = getattr(request, "path", "/")
        if path.split("?", 1)[0] != LINK_WS_PATH:
            return Response(HTTPStatus.NOT_FOUND, "Not Found", Headers(), b"Not Found\n")
        return None

    async def _send_frame(self, ws: Any, frame: dict[str, Any]) -> None:
        await ws.send(json.dumps(frame, separators=(",", ":")))

    def _rate_key(self, ws: Any) -> str:
        addr = getattr(ws, "remote_address", None)
        if isinstance(addr, tuple) and addr:
            return str(addr[0])
        return "local"

    def _verify_token(self, token: str) -> dict[str, str] | None:
        if not token:
            return None
        for stored_token, meta in self._tokens.items():
            if hmac.compare_digest(token, stored_token):
                return meta
        return None

    async def _handle_ws(self, ws: Any) -> None:
        peer: LinkPeer | None = None
        rate_key = self._rate_key(ws)
        try:
            async for raw in ws:
                if isinstance(raw, bytes):
                    raw = raw.decode("utf-8", errors="replace")
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    await self._send_frame(
                        ws,
                        build_link_frame("link.result", ok=False, error="invalid_json"),
                    )
                    continue
                if not isinstance(msg, dict) or not isinstance(msg.get("type"), str):
                    await self._send_frame(
                        ws,
                        build_link_frame("link.result", ok=False, error="missing_type"),
                    )
                    continue
                msg_type = msg["type"]

                if msg_type == "link.ping":
                    await self._send_frame(ws, build_link_frame("link.pong", ts=time.time()))
                    continue

                if msg_type == "link.pong":
                    continue

                if msg_type == "link.pair":
                    if self._rate_limiter.is_limited(rate_key):
                        await self._send_frame(
                            ws,
                            build_link_frame(
                                "link.result",
                                ok=False,
                                error="rate_limited",
                                message="Too many invalid PIN attempts; try again later.",
                            ),
                        )
                        continue
                    candidate = str(msg.get("pin", "")).strip()
                    if not candidate or not hmac.compare_digest(candidate, self.pin):
                        self._rate_limiter.record_failure(rate_key)
                        await self._send_frame(
                            ws,
                            build_link_frame("link.result", ok=False, error="invalid_pin", message="Invalid 6-digit PIN."),
                        )
                        continue

                    self._rate_limiter.reset(rate_key)
                    dev_id = str(msg.get("device_id") or generate_device_id("peer"))
                    dev_name = str(msg.get("device_name") or dev_id)
                    plat = str(msg.get("platform") or "android")
                    token = secrets.token_urlsafe(32)
                    meta = {
                        "peer_id": dev_id,
                        "device_id": dev_id,
                        "device_name": dev_name,
                        "platform": plat,
                    }
                    self._tokens[token] = meta
                    peer = LinkPeer(
                        peer_id=dev_id,
                        device_id=dev_id,
                        device_name=dev_name,
                        platform=plat,
                        session_token=token,
                        ws=ws,
                    )
                    self._peers[peer.peer_id] = peer
                    await self._send_frame(
                        ws,
                        build_link_frame(
                            "link.paired",
                            ok=True,
                            device_id=self.device_id,
                            device_name=self.device_name,
                            platform=self.platform,
                            peer_id=peer.peer_id,
                            session_token=token,
                            port=self.bound_port,
                        ),
                    )
                    if self.on_paired is not None:
                        await _invoke_cb(self.on_paired, peer, msg)
                    continue

                if msg_type == "link.hello":
                    token = str(msg.get("session_token") or "")
                    meta = self._verify_token(token)
                    if meta is None:
                        await self._send_frame(
                            ws,
                            build_link_frame("link.result", ok=False, error="unauthenticated", message="Invalid session token."),
                        )
                        continue
                    peer_id = meta["peer_id"]
                    dev_name = str(msg.get("device_name") or meta["device_name"])
                    plat = str(msg.get("platform") or meta["platform"])
                    meta["device_name"] = dev_name
                    meta["platform"] = plat
                    peer = LinkPeer(
                        peer_id=peer_id,
                        device_id=meta["device_id"],
                        device_name=dev_name,
                        platform=plat,
                        session_token=token,
                        ws=ws,
                    )
                    self._peers[peer.peer_id] = peer
                    await self._send_frame(
                        ws,
                        build_link_frame(
                            "link.status",
                            authenticated=True,
                            device_id=self.device_id,
                            device_name=self.device_name,
                            platform=self.platform,
                            peer_id=peer.peer_id,
                            peers=len(self._peers),
                        ),
                    )
                    if self.on_paired is not None:
                        await _invoke_cb(self.on_paired, peer, msg)
                    continue

                if peer is None:
                    await self._send_frame(
                        ws,
                        build_link_frame(
                            "link.result",
                            ok=False,
                            error="unauthenticated",
                            command_id=msg.get("command_id", ""),
                        ),
                    )
                    continue

                await self._dispatch_authenticated(msg_type, msg, peer, ws)
        except websockets.ConnectionClosed:
            pass
        finally:
            if peer is not None and self._peers.get(peer.peer_id) is peer:
                self._peers.pop(peer.peer_id, None)
                if self.on_disconnected is not None:
                    await _invoke_cb(self.on_disconnected, peer)

    async def _dispatch_authenticated(self, msg_type: str, msg: dict[str, Any], peer: LinkPeer, ws: Any) -> None:
        if msg_type == "link.command":
            command_id = str(msg.get("command_id") or secrets.token_hex(6))
            text = str(msg.get("text") or "")
            decision = route_command(text, local_platform=self.platform)
            enriched = {
                **msg,
                "command_id": command_id,
                "route": {
                    "target": decision.target,
                    "action": decision.action,
                    "command_text": decision.command_text,
                    "clipboard_target": decision.clipboard_target,
                    "remote": decision.remote,
                },
            }
            if self.on_command is not None:
                res = await _invoke_cb(self.on_command, enriched, peer)
                if isinstance(res, dict):
                    frame = build_link_frame("link.result", command_id=command_id, **res)
                else:
                    frame = build_link_frame(
                        "link.result",
                        command_id=command_id,
                        ok=True,
                        target=decision.target,
                        command_text=decision.command_text,
                    )
            else:
                frame = build_link_frame(
                    "link.result",
                    command_id=command_id,
                    ok=True,
                    target=decision.target,
                    action=decision.action,
                    command_text=decision.command_text,
                )
            await self._send_frame(ws, frame)
            return

        if msg_type == "link.result":
            command_id = str(msg.get("command_id") or "")
            fut = self._pending_results.pop(command_id, None)
            if fut is not None and not fut.done():
                fut.set_result(msg)
            return

        if msg_type == "link.context":
            ctx = dict(msg.get("context") or {k: v for k, v in msg.items() if k != "type"})
            peer.last_context = ctx
            self.last_context = ctx
            if self.on_context is not None:
                await _maybe_await(self.on_context(msg, peer))
            return

        if msg_type == "link.clipboard":
            self.last_clipboard = {
                "text": str(msg.get("text") or ""),
                "mime": str(msg.get("mime") or "text/plain"),
                "from_peer": peer.peer_id,
                "ts": time.time(),
            }
            if self.on_clipboard is not None:
                await _maybe_await(self.on_clipboard(msg, peer))
            await self._send_frame(
                ws,
                build_link_frame("link.status", ok=True, clipboard_received=True, device_id=self.device_id),
            )
            return

        if msg_type == "link.status":
            await self._send_frame(
                ws,
                build_link_frame(
                    "link.status",
                    ok=True,
                    authenticated=True,
                    device_id=self.device_id,
                    device_name=self.device_name,
                    platform=self.platform,
                    peers=len(self._peers),
                ),
            )
            return

        if msg_type == "link.stop":
            if self.on_stop is not None:
                await _invoke_cb(self.on_stop, msg, peer)
            await self._send_frame(
                ws,
                build_link_frame("link.status", ok=True, stopped=True, device_id=self.device_id),
            )
            return

        if msg_type == "link.ping":
            await self._send_frame(ws, build_link_frame("link.pong", ts=time.time()))
            return

        if msg_type == "link.pong":
            return

        await self._send_frame(
            ws,
            build_link_frame("link.result", ok=False, error="unknown_event", type_received=msg_type),
        )

    async def send_command(
        self,
        peer_id_or_text: str,
        text: str | None = None,
        *,
        timeout: float = 15.0,
        command_id: str = "",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Forward a command to a connected peer and wait for its `link.result`.

        Accepts either `(peer_id, text)` or a single `(text,)` targeting the active peer.
        """
        if text is None:
            peer = next(iter(self._peers.values()), None)
            if peer is None:
                return {"ok": False, "error": "no_connected_peer", "message": "No phone connected on Blue Air Link."}
            cmd_text = peer_id_or_text
        else:
            peer = self._peers.get(peer_id_or_text)
            if peer is None:
                raise KeyError(f"Unknown or disconnected Link peer: {peer_id_or_text}")
            cmd_text = text
        cid = command_id or secrets.token_hex(6)
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending_results[cid] = fut
        try:
            payload = build_link_frame("link.command", command_id=cid, text=cmd_text, **(extra or {}))
            await self._send_frame(peer.ws, payload)
            async with asyncio.timeout(timeout):
                return await fut
        finally:
            self._pending_results.pop(cid, None)

    async def broadcast_command(self, text: str, *, extra: dict[str, Any] | None = None) -> int:
        """Broadcast a fire-and-forget `link.command` frame to all paired peers."""
        sent = 0
        for peer in list(self._peers.values()):
            cid = secrets.token_hex(6)
            payload = build_link_frame("link.command", command_id=cid, text=text, **(extra or {}))
            try:
                await self._send_frame(peer.ws, payload)
                sent += 1
            except Exception:  # noqa: BLE001
                pass
        return sent

    async def broadcast_clipboard(self, text: str, *, mime: str = "text/plain") -> int:
        """Broadcast clipboard contents to all connected peers, returning recipient count."""
        frame = build_link_frame("link.clipboard", text=text, mime=mime, device_id=self.device_id)
        sent = 0
        for peer in list(self._peers.values()):
            try:
                await self._send_frame(peer.ws, frame)
                sent += 1
            except Exception:  # noqa: BLE001
                pass
        return sent

    async def push_clipboard(self, peer_id: str, text: str, *, mime: str = "text/plain") -> None:
        """Send clipboard contents to a connected Link peer via `link.clipboard`."""
        peer = self._peers.get(peer_id)
        if peer is None:
            raise KeyError(f"Unknown or disconnected Link peer: {peer_id}")
        await self._send_frame(peer.ws, build_link_frame("link.clipboard", text=text, mime=mime))

    async def send_stop(self, peer_id: str | None = None, *, reason: str = "pc_stop") -> int:
        """Broadcast or target a `link.stop` cancellation signal."""
        targets = [self._peers[peer_id]] if peer_id and peer_id in self._peers else list(self._peers.values())
        frame = build_link_frame("link.stop", device_id=self.device_id, reason=reason)
        sent = 0
        for peer in targets:
            try:
                await self._send_frame(peer.ws, frame)
                sent += 1
            except Exception:  # noqa: BLE001
                pass
        return sent

    async def broadcast_stop(self, reason: str = "pc_stop") -> int:
        """Alias for broadcasting a `link.stop` frame to all paired peers."""
        return await self.send_stop(reason=reason)

    async def _relay_loop(self) -> None:
        backoff = 1.0
        while not self._closed and self.relay_url:
            try:
                async with websockets.connect(self.relay_url) as ws:
                    self._relay_ws = ws
                    backoff = 1.0
                    await self._send_frame(
                        ws,
                        build_link_frame(
                            "link.hello",
                            device_id=self.device_id,
                            device_name=self.device_name,
                            platform=self.platform,
                            pin=self.pin,
                            role="host",
                        ),
                    )
                    peer = LinkPeer(
                        peer_id="relay",
                        device_id="relay",
                        device_name="Relay",
                        platform="relay",
                        session_token="",
                        ws=ws,
                    )
                    async for raw in ws:
                        if self._closed:
                            break
                        if isinstance(raw, bytes):
                            raw = raw.decode("utf-8", errors="replace")
                        msg = json.loads(raw)
                        if isinstance(msg, dict) and isinstance(msg.get("type"), str):
                            await self._dispatch_authenticated(msg["type"], msg, peer, ws)
            except asyncio.CancelledError:
                break
            except Exception as exc:  # noqa: BLE001
                log.debug("Link relay connection retry in %.1fs: %s", backoff, exc)
                self._relay_ws = None
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2.0, 30.0)


__all__ = ["LinkPeer", "LinkServer"]
