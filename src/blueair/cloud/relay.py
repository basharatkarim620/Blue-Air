"""Hosted multi-room WebSocket relay for Blue Air Link (/v1/link) across NAT/internet."""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Any
from urllib.parse import parse_qs, urlsplit

import websockets
from websockets.datastructures import Headers
from websockets.http11 import Response

log = logging.getLogger("blueair.cloud.relay")


@dataclass
class _RelayClient:
    ws: Any
    room: str
    device_id: str
    role: str
    joined_at: float = field(default_factory=lambda: asyncio.get_running_loop().time())


class RelayServer:
    """Zero-trust room-based WebSocket message broker for paired Blue Air devices."""

    def __init__(self, host: str = "0.0.0.0", port: int = 8780) -> None:
        self.host = host
        self.port = int(port)
        self._rooms: dict[str, dict[Any, _RelayClient]] = {}
        self._server: Any = None

    def _http_check(self, _conn: Any, request: Any) -> Response | None:
        path = urlsplit(request.path).path
        if path in {"/", "/health"}:
            body = json.dumps({"ok": True, "service": "blueair-ws-relay", "rooms": len(self._rooms)}).encode("utf-8")
            return Response(HTTPStatus.OK, "OK", Headers([("Content-Type", "application/json")]), body)
        if path not in {"/v1/link", "/v1/session"}:
            return Response(HTTPStatus.NOT_FOUND, "Not Found", Headers([("Content-Type", "text/plain")]), b"not found")
        return None

    async def _handler(self, ws: Any) -> None:
        req_path = getattr(getattr(ws, "request", None), "path", "/v1/link")
        parsed = urlsplit(req_path)
        query = parse_qs(parsed.query)
        room = (query.get("room") or ["default"])[0].strip() or "default"
        device_id = (query.get("device_id") or [""])[0].strip()
        role = (query.get("role") or ["peer"])[0].strip()

        client = _RelayClient(ws=ws, room=room, device_id=device_id, role=role)
        room_clients = self._rooms.setdefault(room, {})
        room_clients[ws] = client

        try:
            async for raw in ws:
                if isinstance(raw, bytes):
                    for peer_ws in list(room_clients):
                        if peer_ws is not ws:
                            try:
                                await peer_ws.send(raw)
                            except Exception:  # noqa: BLE001
                                pass
                    continue
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    msg = None
                if isinstance(msg, dict) and msg.get("type") == "link.hello":
                    new_room = str(msg.get("room_id") or msg.get("pin") or room).strip() or room
                    if new_room != client.room:
                        room_clients.pop(ws, None)
                        if not room_clients:
                            self._rooms.pop(client.room, None)
                        client.room = new_room
                        room_clients = self._rooms.setdefault(new_room, {})
                        room_clients[ws] = client
                    client.device_id = str(msg.get("device_id") or client.device_id)
                for peer_ws in list(room_clients):
                    if peer_ws is not ws:
                        try:
                            await peer_ws.send(raw)
                        except Exception:  # noqa: BLE001
                            pass
        except websockets.ConnectionClosed:
            pass
        finally:
            bucket = self._rooms.get(client.room)
            if bucket is not None:
                bucket.pop(ws, None)
                if not bucket:
                    self._rooms.pop(client.room, None)

    async def start(self) -> RelayServer:
        self._server = await websockets.serve(
            self._handler,
            self.host,
            self.port,
            max_size=8 * 1024 * 1024,
            process_request=self._http_check,
        )
        sockets = getattr(self._server, "sockets", None) or []
        if sockets:
            self.port = int(sockets[0].getsockname()[1])
        return self

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None


async def serve_relay(host: str = "0.0.0.0", port: int = 8780) -> None:
    server = await RelayServer(host=host, port=port).start()
    log.info("Blue Air WebSocket Relay listening on %s:%s", server.host, server.port)
    try:
        await asyncio.Future()
    finally:
        await server.stop()
