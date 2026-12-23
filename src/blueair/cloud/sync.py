"""Async cloud backend client for Blue Air Supabase Edge Relay & state sync."""

from __future__ import annotations

import ipaddress
import os
from typing import Any
from urllib.parse import urlsplit

import httpx

DEFAULT_SUPABASE_URL = "https://soqgylafkwrrvlvuwbhw.supabase.co"
DEFAULT_CLOUD_API_URL = f"{DEFAULT_SUPABASE_URL}/functions/v1/blueair-relay"
DEFAULT_SUPABASE_PUBLISHABLE_KEY = "sb_publishable_uD7LbkIx_AenFPKePNoatA_qFlKGoEC"


def _is_local_or_lan(host: str | None) -> bool:
    if not host:
        return False
    name = host.strip("[]").lower().rstrip(".")
    if name == "localhost" or name.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_loopback or ip.is_private


def validate_api_base_url(url: str | None) -> str:
    """Validate an HTTPS cloud API base URL (cleartext http allowed only for loopback/LAN)."""
    cleaned = (url or "").strip().rstrip("/")
    if not cleaned:
        return ""
    parts = urlsplit(cleaned)
    host = parts.hostname
    if parts.username is not None or parts.password is not None:
        raise ValueError("API base URL must not contain embedded credentials")
    if parts.scheme == "https" and host:
        return cleaned
    if parts.scheme == "http" and _is_local_or_lan(host):
        return cleaned
    raise ValueError("API base URL must use https:// (or http:// only on localhost/LAN)")


def validate_ws_url(url: str | None) -> str:
    """Validate a WebSocket URL (wss:// for remote hosts; ws:// allowed on loopback/LAN)."""
    cleaned = (url or "").strip()
    if not cleaned:
        return ""
    parts = urlsplit(cleaned)
    host = parts.hostname
    if parts.username is not None or parts.password is not None:
        raise ValueError("WebSocket URL must not contain embedded credentials")
    if parts.scheme == "wss" and host:
        return cleaned
    if parts.scheme == "ws" and _is_local_or_lan(host):
        return cleaned
    raise ValueError("Remote WebSocket URL must use wss:// (ws:// is allowed only on localhost/LAN)")


class CloudSyncClient:
    """Async REST client for Blue Air cloud pairing, relay events, and settings sync."""

    def __init__(
        self,
        *,
        api_base_url: str | None = None,
        auth_token: str | None = None,
        room_token: str | None = None,
        timeout_s: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        env_url = os.environ.get("BLUEAIR_API_URL") or DEFAULT_CLOUD_API_URL
        self.api_base_url = validate_api_base_url(api_base_url if api_base_url is not None else env_url) or DEFAULT_CLOUD_API_URL
        self.auth_token = (auth_token or "").strip()
        self.room_token = (room_token or "").strip()
        self.timeout_s = max(1.0, float(timeout_s))
        self._transport = transport

    def _headers(self, *, room_token: str | None = None) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.auth_token:
            headers["Authorization"] = f"Bearer {self.auth_token}"
        tok = (room_token if room_token is not None else self.room_token).strip()
        if tok:
            headers["x-blueair-room-token"] = tok
        return headers

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=httpx.Timeout(self.timeout_s),
            transport=self._transport,
            follow_redirects=False,
        )

    async def health(self) -> dict[str, Any]:
        async with self._client() as client:
            resp = await client.get(f"{self.api_base_url}/health")
            resp.raise_for_status()
            return dict(resp.json())

    async def pair_create(
        self,
        *,
        device_id: str,
        device_name: str,
        platform: str = "windows",
        pin: str | None = None,
        relay_ws_url: str = "",
        brain_ws_url: str = "",
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "device_id": device_id,
            "device_name": device_name,
            "platform": platform,
            "relay_ws_url": relay_ws_url,
            "brain_ws_url": brain_ws_url,
        }
        if pin:
            body["pin"] = pin
        async with self._client() as client:
            resp = await client.post(
                f"{self.api_base_url}/pair/create",
                headers=self._headers(),
                json=body,
            )
            resp.raise_for_status()
            data = dict(resp.json())
            if tok := str(data.get("room_token") or "").strip():
                self.room_token = tok
            return data

    async def pair_join(self, pin: str) -> dict[str, Any]:
        async with self._client() as client:
            resp = await client.post(
                f"{self.api_base_url}/pair/join",
                headers=self._headers(),
                json={"pin": pin.strip()},
            )
            resp.raise_for_status()
            data = dict(resp.json())
            if tok := str(data.get("room_token") or "").strip():
                self.room_token = tok
            return data

    async def relay_push(
        self,
        *,
        room_id: str,
        source_device_id: str,
        target_device_id: str,
        event_type: str,
        payload: dict[str, Any],
        room_token: str | None = None,
    ) -> dict[str, Any]:
        async with self._client() as client:
            resp = await client.post(
                f"{self.api_base_url}/relay/push",
                headers=self._headers(room_token=room_token),
                json={
                    "room_id": room_id,
                    "source_device_id": source_device_id,
                    "target_device_id": target_device_id,
                    "event_type": event_type,
                    "payload": payload,
                },
            )
            resp.raise_for_status()
            return dict(resp.json())

    async def relay_pull(
        self,
        *,
        room_id: str,
        target_device_id: str,
        room_token: str | None = None,
    ) -> list[dict[str, Any]]:
        async with self._client() as client:
            resp = await client.post(
                f"{self.api_base_url}/relay/pull",
                headers=self._headers(room_token=room_token),
                json={"room_id": room_id, "target_device_id": target_device_id},
            )
            resp.raise_for_status()
            data = resp.json()
            events = data.get("events", [])
            return list(events) if isinstance(events, list) else []

    async def state_sync(
        self,
        *,
        settings: dict[str, Any] | None = None,
        device: dict[str, Any] | None = None,
        message: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {}
        if settings is not None:
            body["settings"] = settings
        if device is not None:
            body["device"] = device
        if message is not None:
            body["message"] = message
        async with self._client() as client:
            resp = await client.post(
                f"{self.api_base_url}/state/sync",
                headers=self._headers(),
                json=body,
            )
            resp.raise_for_status()
            return dict(resp.json())

    async def state_pull(self) -> dict[str, Any]:
        async with self._client() as client:
            resp = await client.get(
                f"{self.api_base_url}/state/pull",
                headers=self._headers(),
            )
            resp.raise_for_status()
            return dict(resp.json())
