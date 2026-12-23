"""End-to-end integration tests for Blue Air Link over real loopback WebSockets."""

from __future__ import annotations

import asyncio
import json

import pytest
import websockets
from websockets.exceptions import InvalidStatus

from blueair.decide.fake import FakeDecider
from blueair.commands import parse_line
from blueair.link import (
    DEFAULT_LINK_PORT,
    LINK_EVENTS,
    LINK_WS_PATH,
    MDNS_SERVICE_TYPE,
    PairingInfo,
    LinkServer,
    build_link_frame,
    generate_pin,
    route_command,
)
from blueair.safety.gate import SafetyGate

from brain_host import as_brain_host


def test_pairing_info_uri_and_qr_payload_round_trip() -> None:
    pin = generate_pin()
    assert len(pin) == 6 and pin.isdigit()
    assert DEFAULT_LINK_PORT == 8766
    assert LINK_WS_PATH == "/v1/link"
    assert MDNS_SERVICE_TYPE == "_blueair._tcp.local."
    assert {"link.pair", "link.paired", "link.hello", "link.command", "link.result", "link.context", "link.clipboard", "link.stop", "link.ping", "link.pong"}.issubset(set(LINK_EVENTS))

    info = PairingInfo(
        host="192.168.1.50",
        port=8766,
        pin=pin,
        device_id="win-main-1",
        device_name="Workstation",
        relay_url="wss://relay.blueair.example/v1",
    )
    uri = info.to_uri()
    assert uri.startswith("blueair://pair?")
    assert PairingInfo.from_uri(uri) == info
    assert PairingInfo.from_uri(info.to_qr_payload()) == info

    with pytest.raises(ValueError):
        PairingInfo.from_uri("https://evil.example/pair")


@pytest.mark.parametrize(
    ("phrase", "local_platform", "expected_target", "expected_action", "expected_cmd", "expected_remote"),
    [
        ("PC pe Chrome kholo", "android", "pc", "command", "Chrome kholo", True),
        ("PC pe Chrome kholo", "windows", "pc", "command", "Chrome kholo", False),
        ("Phone pe WhatsApp kholo", "windows", "phone", "command", "WhatsApp kholo", True),
        ("Phone pe WhatsApp kholo", "android", "phone", "command", "WhatsApp kholo", False),
        ("पीसी पर नोटपैड खोलो", "android", "pc", "command", "नोटपैड खोलो", True),
        ("फ़ोन पर मैप्स खोलो", "windows", "phone", "command", "मैप्स खोलो", True),
        ("on my phone open Spotify", "windows", "phone", "command", "open Spotify", True),
        ("open Gmail on my pc", "android", "pc", "command", "open Gmail", True),
        ("send clipboard to phone", "windows", "phone", "clipboard", "", True),
        ("फोन पर क्लिपबोर्ड भेजो", "windows", "phone", "clipboard", "", True),
        ("pc pe clipboard bhejo", "android", "pc", "clipboard", "", True),
        ("open Notepad", "windows", "pc", "command", "open Notepad", False),
    ],
)
def test_cross_device_trilingual_routing(
    phrase: str,
    local_platform: str,
    expected_target: str,
    expected_action: str,
    expected_cmd: str,
    expected_remote: bool,
) -> None:
    d = route_command(phrase, local_platform=local_platform)
    assert d.target == expected_target
    assert d.action == expected_action
    assert d.command_text == expected_cmd
    assert d.remote is expected_remote


def test_link_loopback_pairing_reconnect_heartbeat_and_handoff(monkeypatch: pytest.MonkeyPatch) -> None:
    as_brain_host(monkeypatch, "windows")
    gate = SafetyGate(FakeDecider({"risk": 0}), platform="windows", confirmations=True)

    async def run() -> None:
        paired_events: list[tuple[str, str]] = []
        disconnected_ids: list[str] = []
        clipboards: list[tuple[str, str]] = []
        contexts: list[dict] = []
        stops: list[str] = []
        commands_seen: list[dict] = []

        async def handle_cmd(msg: dict, peer) -> dict:
            commands_seen.append(msg)
            cmd_text = msg["route"]["command_text"]
            if "rm -rf" in cmd_text or "tab band" in cmd_text.lower():
                cmd = parse_line("press control+w")
                verdict = await gate.finalize(cmd, await gate.assess(cmd, None, f"Task: {cmd_text}"))
                if verdict.action != "allow":
                    return {"ok": False, "error": f"safety_{verdict.action}", "reason": verdict.reason}
            return {"ok": True, "target": msg["route"]["target"], "executed": cmd_text}

        server = LinkServer(
            host="127.0.0.1",
            port=0,
            pin="246810",
            device_id="pc-host",
            device_name="Desktop PC",
            platform="windows",
            max_pin_attempts=3,
            on_paired=lambda peer, _msg=None: paired_events.append((peer.peer_id, peer.device_name)),
            on_disconnected=lambda peer: disconnected_ids.append(peer.peer_id),
            on_command=handle_cmd,
            on_clipboard=lambda msg, peer: clipboards.append((peer.peer_id, msg["text"])),
            on_context=lambda msg, _peer: contexts.append(msg),
            on_stop=lambda msg, peer: stops.append(f"{peer.peer_id}:{msg.get('reason', '')}"),
        )

        info = await server.start()
        try:
            assert server.bound_port > 0
            assert info.pin == "246810"
            ws_url = f"ws://127.0.0.1:{server.bound_port}{LINK_WS_PATH}"
            bad_url = f"ws://127.0.0.1:{server.bound_port}/wrong"

            # Non-/v1/link path returns HTTP 404.
            with pytest.raises(InvalidStatus) as exc:
                async with websockets.connect(bad_url):
                    pass
            assert exc.value.response.status_code == 404

            async with websockets.connect(ws_url) as ws:
                # 1. Unauthenticated command refused.
                await ws.send(json.dumps(build_link_frame("link.command", command_id="c0", text="PC pe Chrome kholo")))
                unauth = json.loads(await ws.recv())
                assert unauth["type"] == "link.result"
                assert unauth["ok"] is False
                assert unauth["error"] == "unauthenticated"

                # 2. Wrong PIN fails and triggers invalid_pin.
                await ws.send(json.dumps(build_link_frame("link.pair", pin="000000", device_id="phone-1", device_name="Pixel 9")))
                wrong = json.loads(await ws.recv())
                assert wrong["type"] == "link.result"
                assert wrong["ok"] is False and wrong["error"] == "invalid_pin"

                # 3. Valid PIN succeeds with link.paired + session_token.
                await ws.send(
                    json.dumps(
                        build_link_frame(
                            "link.pair",
                            pin="246810",
                            device_id="phone-1",
                            device_name="Pixel 9",
                            platform="android",
                        )
                    )
                )
                paired = json.loads(await ws.recv())
                assert paired["type"] == "link.paired"
                assert paired["ok"] is True
                assert paired["device_id"] == "pc-host"
                token = paired["session_token"]
                assert len(token) >= 20
                assert ("phone-1", "Pixel 9") in paired_events
                assert server.peer_count() == 1

            # Wait briefly for disconnect callback from closed first socket.
            for _ in range(40):
                if "phone-1" in disconnected_ids:
                    break
                await asyncio.sleep(0.01)
            assert "phone-1" in disconnected_ids

            # 4. Reconnect via link.hello with session_token (wrong token rejected first).
            async with websockets.connect(ws_url) as ws2:
                await ws2.send(json.dumps(build_link_frame("link.hello", session_token="invalid-token")))
                bad_hello = json.loads(await ws2.recv())
                assert bad_hello["ok"] is False and bad_hello["error"] == "unauthenticated"

                await ws2.send(json.dumps(build_link_frame("link.hello", session_token=token, device_name="Pixel 9 Pro")))
                hello_ok = json.loads(await ws2.recv())
                assert hello_ok["type"] == "link.status" and hello_ok["authenticated"] is True

                # 5. Heartbeat link.ping -> link.pong.
                await ws2.send(json.dumps(build_link_frame("link.ping")))
                pong = json.loads(await ws2.recv())
                assert pong["type"] == "link.pong"

                # 6. Phone -> PC command routing + result.
                await ws2.send(json.dumps(build_link_frame("link.command", command_id="cmd-pc", text="PC pe Chrome kholo")))
                res = json.loads(await ws2.recv())
                assert res["type"] == "link.result"
                assert res["command_id"] == "cmd-pc"
                assert res["ok"] is True
                assert res["target"] == "pc"
                assert res["executed"] == "Chrome kholo"

                # Safety-gated command from linked peer cannot auto-bypass confirmations.
                await ws2.send(json.dumps(build_link_frame("link.command", command_id="cmd-gate", text="tab band karo")))
                gated = json.loads(await ws2.recv())
                assert gated["ok"] is False
                assert gated["error"] == "safety_confirm"

                # 7. Shared link.context update.
                await ws2.send(json.dumps(build_link_frame("link.context", context={"frontmost_app": "WhatsApp", "summary": "Chatting"})))
                # 8. Two-way link.clipboard (Phone -> PC).
                await ws2.send(json.dumps(build_link_frame("link.clipboard", text="hello from android")))
                clip_ack = json.loads(await ws2.recv())
                assert clip_ack["type"] == "link.status" and clip_ack["clipboard_received"] is True
                assert clipboards == [("phone-1", "hello from android")]
                assert server.last_clipboard is not None and server.last_clipboard["text"] == "hello from android"
                assert server.last_context.get("frontmost_app") == "WhatsApp"
                assert len(contexts) == 1

                # 9. PC -> Phone broadcast_clipboard and send_command (1-arg & 2-arg).
                sent_count = await server.broadcast_clipboard("otp=free text from pc")
                assert sent_count == 1
                pc_clip = json.loads(await ws2.recv())
                assert pc_clip["type"] == "link.clipboard" and pc_clip["text"] == "otp=free text from pc"

                async def _responder() -> None:
                    req = json.loads(await ws2.recv())
                    assert req["type"] == "link.command"
                    await ws2.send(json.dumps(build_link_frame("link.result", command_id=req["command_id"], ok=True, app="WhatsApp")))

                responder_task = asyncio.create_task(_responder())
                phone_reply = await server.send_command("Phone pe WhatsApp kholo", timeout=5.0)
                await responder_task
                assert phone_reply["ok"] is True and phone_reply["app"] == "WhatsApp"

                # 10. Emergency link.stop propagation both directions.
                await server.broadcast_stop(reason="double_esc")
                stop_frame = json.loads(await ws2.recv())
                assert stop_frame["type"] == "link.stop" and stop_frame["reason"] == "double_esc"

                await ws2.send(json.dumps(build_link_frame("link.stop", reason="phone_stop_btn")))
                stop_ack = json.loads(await ws2.recv())
                assert stop_ack["type"] == "link.status" and stop_ack["stopped"] is True
                assert stops == ["phone-1:phone_stop_btn"]
        finally:
            await server.stop()

    asyncio.run(run())


def test_link_pin_rate_limiting() -> None:
    async def run() -> None:
        server = LinkServer(host="127.0.0.1", port=0, pin="999999", max_pin_attempts=3, lock_window_s=60.0)
        await server.start()
        try:
            ws_url = f"ws://127.0.0.1:{server.bound_port}{LINK_WS_PATH}"
            async with websockets.connect(ws_url) as ws:
                for _ in range(3):
                    await ws.send(json.dumps(build_link_frame("link.pair", pin="111111")))
                    reply = json.loads(await ws.recv())
                    assert reply["error"] == "invalid_pin"

                # 4th attempt (even with valid PIN!) is blocked once rate limit hits.
                await ws.send(json.dumps(build_link_frame("link.pair", pin="999999")))
                blocked = json.loads(await ws.recv())
                assert blocked["ok"] is False
                assert blocked["error"] == "rate_limited"
        finally:
            await server.stop()

    asyncio.run(run())
