"""Unit and integration tests for Blue Air Cloud Sync, URL validation, and WebSocket relay."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
import websockets

from blueair.cloud import CloudSyncClient, RelayServer, validate_api_base_url, validate_ws_url
from blueair.config import load_config
from blueair.windows_ui.settings import SettingsState, load_settings_state, save_settings_to_config


def test_url_validators_enforce_tls_for_remote_hosts() -> None:
    assert validate_api_base_url("https://relay.example.com/v1/") == "https://relay.example.com/v1"
    assert validate_api_base_url("http://127.0.0.1:8780") == "http://127.0.0.1:8780"
    assert validate_ws_url("wss://relay.example.com/v1/link") == "wss://relay.example.com/v1/link"
    assert validate_ws_url("ws://192.168.1.50:8765/v1/session") == "ws://192.168.1.50:8765/v1/session"

    with pytest.raises(ValueError):
        validate_api_base_url("http://relay.example.com/v1")
    with pytest.raises(ValueError):
        validate_ws_url("ws://relay.example.com/v1/link")
    with pytest.raises(ValueError):
        validate_api_base_url("https://user:pass@example.com/v1")


def test_config_and_settings_persist_server_urls_without_secrets(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("BLUEAIR_SERVER_MODE", "cloud")
    monkeypatch.setenv("BLUEAIR_API_URL", "https://api.example.com/blueair")
    monkeypatch.setenv("BLUEAIR_WS_URL", "wss://ws.example.com/v1/session")
    cfg = load_config()
    assert cfg.server_mode == "cloud"
    assert cfg.api_base_url == "https://api.example.com/blueair"
    assert cfg.brain_ws_url == "wss://ws.example.com/v1/session"

    toml_path = tmp_path / "config.toml"
    state = SettingsState(
        server_mode="cloud",
        api_base_url="https://api.example.com/blueair",
        brain_ws_url="wss://ws.example.com/v1/session",
        link_relay_url="wss://ws.example.com/v1/link",
    )
    save_settings_to_config(state, toml_path)
    raw = toml_path.read_text(encoding="utf-8")
    assert "api_key" not in raw.lower()
    reloaded = load_settings_state(toml_path)
    assert reloaded.server_mode == "cloud"
    assert reloaded.api_base_url == "https://api.example.com/blueair"
    assert reloaded.brain_ws_url == "wss://ws.example.com/v1/session"


def test_cloud_sync_client_pair_and_relay_roundtrip() -> None:
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json={"ok": True, "service": "blueair-relay", "version": "0.3.0"})
        if request.url.path.endswith("/pair/create"):
            return httpx.Response(200, json={"ok": True, "room_id": "room-1", "pin": "123456", "room_token": "tok-pc"})
        if request.url.path.endswith("/pair/join"):
            return httpx.Response(200, json={"ok": True, "room_id": "room-1", "room_token": "tok-phone"})
        if request.url.path.endswith("/relay/push"):
            assert request.headers.get("x-blueair-room-token") == "tok-phone"
            return httpx.Response(200, json={"ok": True, "id": "ev-1"})
        if request.url.path.endswith("/relay/pull"):
            assert request.headers.get("x-blueair-room-token") == "tok-pc"
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "events": [
                        {
                            "id": "ev-1",
                            "source_device_id": "phone-1",
                            "target_device_id": "pc-1",
                            "event_type": "link.command",
                            "payload": {"text": "open chrome"},
                        }
                    ],
                },
            )
        return httpx.Response(404, json={"ok": False})

    async def _run() -> None:
        client = CloudSyncClient(
            api_base_url="https://api.example.com/relay",
            transport=httpx.MockTransport(handler),
        )
        h = await client.health()
        assert h["ok"] is True

        created = await client.pair_create(device_id="pc-1", device_name="My Windows PC")
        assert created["room_id"] == "room-1"

        phone_client = CloudSyncClient(
            api_base_url="https://api.example.com/relay",
            transport=httpx.MockTransport(handler),
        )
        joined = await phone_client.pair_join("123456")
        assert joined["room_id"] == "room-1"

        pushed = await phone_client.relay_push(
            room_id="room-1",
            source_device_id="phone-1",
            target_device_id="pc-1",
            event_type="link.command",
            payload={"text": "open chrome"},
        )
        assert pushed["ok"] is True

        events = await client.relay_pull(room_id="room-1", target_device_id="pc-1")
        assert len(events) == 1
        assert events[0]["payload"]["text"] == "open chrome"
        assert ("GET", "/relay/health") in seen

    asyncio.run(_run())


def test_relay_server_brokers_messages_across_devices() -> None:
    async def _run() -> None:
        srv = await RelayServer(host="127.0.0.1", port=0).start()
        try:
            uri_pc = f"ws://127.0.0.1:{srv.port}/v1/link?room=room42&device_id=pc1"
            uri_phone = f"ws://127.0.0.1:{srv.port}/v1/link?room=room42&device_id=phone1"
            async with websockets.connect(uri_pc) as pc_ws, websockets.connect(uri_phone) as phone_ws:
                await phone_ws.send(json.dumps({"type": "link.command", "text": "open calculator"}))
                async with asyncio.timeout(3.0):
                    raw = await pc_ws.recv()
                msg = json.loads(raw)
                assert msg["type"] == "link.command"
                assert msg["text"] == "open calculator"
        finally:
            await srv.stop()

    asyncio.run(_run())
