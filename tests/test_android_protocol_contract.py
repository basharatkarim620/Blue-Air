"""Static contract checks: Android Kotlin protocol models match protocol/freefall-protocol.v1.json."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = ROOT / "protocol" / "freefall-protocol.v1.json"
ANDROID_ROOT = ROOT / "clients" / "android"
PROTOCOL_MODELS_PATH = (
    ANDROID_ROOT / "app" / "src" / "main" / "java" / "com" / "blueair" / "android" / "protocol" / "ProtocolModels.kt"
)
MEDIA_CODEC_PATH = (
    ANDROID_ROOT / "app" / "src" / "main" / "java" / "com" / "blueair" / "android" / "protocol" / "MediaCodec.kt"
)
MANIFEST_PATH = ANDROID_ROOT / "app" / "src" / "main" / "AndroidManifest.xml"
GRADLE_APP_PATH = ANDROID_ROOT / "app" / "build.gradle.kts"


def _load_spec() -> dict:
    return json.loads(SPEC_PATH.read_text(encoding="utf-8"))


def _extract_object_body(source: str, object_name: str) -> str:
    m = re.search(rf"object\s+{re.escape(object_name)}\s*\{{", source)
    assert m is not None, f"Kotlin object {object_name!r} not found"
    depth = 0
    start = m.end() - 1
    for i in range(start, len(source)):
        ch = source[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return source[start + 1 : i]
    raise AssertionError(f"Unclosed brace for Kotlin object {object_name!r}")


def _parse_const_vals(body: str) -> dict[str, str]:
    return {m.group(1): m.group(2) for m in re.finditer(r'const\s+val\s+([A-Z0-9_]+)\s*=\s*"([^"]*)"', body)}


def _parse_int_consts(body: str) -> dict[str, int]:
    return {m.group(1): int(m.group(2)) for m in re.finditer(r"const\s+val\s+([A-Z0-9_]+)\s*=\s*(\d+)\b", body)}


def _parse_string_collection(body: str, val_name: str, constants: dict[str, str]) -> list[str]:
    m = re.search(
        rf"val\s+{re.escape(val_name)}\s*:\s*(?:Set|List)<String>\s*=\s*(?:setOf|listOf)\((.*?)\)",
        body,
        re.DOTALL,
    )
    assert m is not None, f"Kotlin collection {val_name!r} not found"
    items: list[str] = []
    for raw in m.group(1).split(","):
        token = raw.strip()
        if not token or token.startswith("//"):
            continue
        if token.startswith('"') and token.endswith('"'):
            items.append(token[1:-1])
        else:
            assert token in constants, f"Unknown constant {token!r} in {val_name}"
            items.append(constants[token])
    return items


def _parse_data_class_wire_fields(source: str, class_name: str) -> set[str]:
    m = re.search(
        rf"data\s+class\s+{re.escape(class_name)}\s*\((.*?)\)\s*(?:\{{|$)",
        source,
        re.DOTALL | re.MULTILINE,
    )
    assert m is not None, f"Kotlin data class {class_name!r} not found"
    fields: set[str] = set()
    for line in m.group(1).splitlines():
        line = line.strip().rstrip(",")
        if not line or line.startswith("//"):
            continue
        serial_m = re.search(r'@SerialName\("([^"]+)"\)', line)
        val_m = re.search(r"\bval\s+([A-Za-z_][A-Za-z0-9_]*)\s*:", line)
        if not val_m:
            continue
        fields.add(serial_m.group(1) if serial_m else val_m.group(1))
    return fields


def _extract_event_split_from_spec(spec: dict) -> tuple[set[str], set[str], dict[str, str]]:
    envelope = spec["$defs"]["Envelope"]
    c2b: set[str] = set()
    b2c: set[str] = set()
    event_to_def: dict[str, str] = {}
    for rule in envelope["allOf"]:
        t_prop = rule["if"]["properties"]["type"]
        names = [t_prop["const"]] if "const" in t_prop else list(t_prop["enum"])
        then_block = rule["then"]
        is_brain = then_block.get("$ref") == "#/$defs/BrainEnvelope"
        data_ref = then_block["properties"]["data"]["$ref"]
        def_name = data_ref.removeprefix("#/$defs/")
        for ev in names:
            event_to_def[ev] = def_name
            if is_brain:
                b2c.add(ev)
            else:
                c2b.add(ev)
    assert c2b | b2c == set(envelope["properties"]["type"]["enum"])
    assert not (c2b & b2c)
    return c2b, b2c, event_to_def


def _unwrap_object_schema(spec: dict, schema: dict) -> dict:
    while True:
        if "$ref" in schema:
            schema = spec["$defs"][schema["$ref"].removeprefix("#/$defs/")]
            continue
        if "anyOf" in schema:
            non_null = [s for s in schema["anyOf"] if s.get("type") != "null"]
            if len(non_null) == 1:
                schema = non_null[0]
                continue
        return schema


def test_android_gradle_project_and_manifest_present() -> None:
    assert (ANDROID_ROOT / "gradlew").is_file()
    assert (ANDROID_ROOT / "gradle" / "wrapper" / "gradle-wrapper.properties").is_file()
    assert GRADLE_APP_PATH.is_file()
    assert MANIFEST_PATH.is_file()

    manifest = MANIFEST_PATH.read_text(encoding="utf-8")
    assert 'android:scheme="blueair"' in manifest
    assert 'android:host="pair"' in manifest
    assert "com.blueair.android" in GRADLE_APP_PATH.read_text(encoding="utf-8")


def test_android_protocol_events_exact_parity() -> None:
    spec = _load_spec()
    src = PROTOCOL_MODELS_PATH.read_text(encoding="utf-8")
    obj = _extract_object_body(src, "ProtocolEvents")
    str_consts = _parse_const_vals(obj)
    int_consts = _parse_int_consts(obj)

    assert int_consts["PROTOCOL_VERSION"] == spec["x-version"] == 1
    assert str_consts["DEFAULT_PATH"] == spec["x-endpoint"]["path"] == "/v1/session"
    assert str_consts["DEFAULT_URL"] == spec["x-endpoint"]["default_url"] == "ws://127.0.0.1:8765/v1/session"

    c2b_kt = _parse_string_collection(obj, "CLIENT_TO_BRAIN_EVENTS", str_consts)
    b2c_kt = _parse_string_collection(obj, "BRAIN_TO_CLIENT_EVENTS", str_consts)

    c2b_spec, b2c_spec, _ = _extract_event_split_from_spec(spec)
    assert len(c2b_kt) == len(c2b_spec) == 19
    assert set(c2b_kt) == c2b_spec
    assert len(b2c_kt) == len(b2c_spec) == 15
    assert set(b2c_kt) == b2c_spec


def test_android_modes_and_capabilities_match_protocol() -> None:
    spec = _load_spec()
    src = PROTOCOL_MODELS_PATH.read_text(encoding="utf-8")

    modes_body = _extract_object_body(src, "ProtocolModes")
    mode_consts = _parse_const_vals(modes_body)
    all_modes = set(_parse_string_collection(modes_body, "ALL", mode_consts))
    android_modes = _parse_string_collection(modes_body, "ANDROID_MODES", mode_consts)
    assert all_modes == set(spec["x-modes"])
    assert set(android_modes).issubset(all_modes)
    assert spec["x-default-mode"] in android_modes

    caps_body = _extract_object_body(src, "ProtocolCapabilities")
    cap_consts = _parse_const_vals(caps_body)
    assert set(cap_consts.values()) == set(spec["x-capabilities"])
    android_caps = _parse_string_collection(caps_body, "ANDROID_DEFAULT", cap_consts)
    assert set(android_caps).issubset(set(spec["x-capabilities"]))
    assert {"ax.query", "ax.elements", "voice.out"}.issubset(set(android_caps))


def test_android_media_codec_matches_binary_header_spec() -> None:
    spec = _load_spec()
    media = spec["x-media"]
    src = MEDIA_CODEC_PATH.read_text(encoding="utf-8")
    codec_body = _extract_object_body(src, "MediaCodec")
    str_consts = _parse_const_vals(codec_body)
    int_consts = _parse_int_consts(codec_body)

    assert str_consts["HEADER_STRUCT"] == media["header_struct"] == ">BdI"
    assert int_consts["HEADER_BYTES"] == media["header_bytes"] == 13
    assert int_consts["AUDIO_SAMPLE_RATE_HZ"] == 24000
    assert int_consts["AUDIO_CHANNELS"] == 1
    assert int_consts["AUDIO_BITS_PER_SAMPLE"] == 16
    assert "ByteOrder.BIG_ENDIAN" in src

    kinds_found: dict[str, str] = {}
    for m in re.finditer(r'([A-Z_]+)\((\d+),\s*"([^"]+)"\)', src):
        kinds_found[m.group(2)] = m.group(3)
    expected_kinds = {code: info["name"] for code, info in media["kinds"].items()}
    assert kinds_found == expected_kinds


def test_android_wire_structs_cover_required_and_known_protocol_fields() -> None:
    spec = _load_spec()
    src = PROTOCOL_MODELS_PATH.read_text(encoding="utf-8")
    defs = spec["$defs"]
    _, _, event_to_def = _extract_event_split_from_spec(spec)

    def _ev_schema(event_name: str) -> dict:
        return defs[event_to_def[event_name]]

    mappings: list[tuple[str, dict]] = [
        ("Envelope", defs["Envelope"]),
        ("DisplayInfo", defs["Display"]),
        ("SessionCreate", _ev_schema("session.create")),
        ("SessionCreated", _ev_schema("session.created")),
        ("InputTextAppend", _ev_schema("input.text.append")),
        ("CommandResults", _ev_schema("computer.command.results")),
        ("CommandResult", defs["CommandResult"]),
        ("InputNack", _ev_schema("computer.input.nack")),
        ("TaskAction", _ev_schema("task.activate")),
        ("ConfirmReply", _ev_schema("confirm.reply")),
        ("PointerPoint", _unwrap_object_schema(spec, defs["ClientState"]["properties"]["pointer"])),
        ("AxFocusInfo", _unwrap_object_schema(spec, defs["ClientState"]["properties"]["ax_focus"])),
        ("ClientState", _ev_schema("client.state")),
        ("FrameMeta", _ev_schema("media.frame.meta")),
        ("LiveStart", _ev_schema("live.start")),
        ("AXElement", defs["AXElement"]),
        ("AXResult", _ev_schema("ax.result")),
        ("AXElements", _ev_schema("ax.elements")),
        ("MemorySet", _ev_schema("memory.set")),
        ("AnswerInsert", _ev_schema("answer.insert")),
        ("DrawEvent", _ev_schema("draw.event")),
        ("LabelUpdated", _ev_schema("computer.label.updated")),
        ("TargetPoint", _unwrap_object_schema(spec, defs["WireCommand"]["properties"]["target"])),
        ("ElementRef", _unwrap_object_schema(spec, defs["WireCommand"]["properties"]["element"])),
        ("CommandImage", _unwrap_object_schema(spec, defs["WireCommand"]["properties"]["image"])),
        ("WireCommand", defs["WireCommand"]),
        ("Commands", _ev_schema("computer.commands")),
        ("SafetyEvent", _ev_schema("computer.safety.started")),
        ("ConfirmRequest", _ev_schema("confirm.request")),
        ("InkDraw", _ev_schema("ink.draw")),
        ("Say", _ev_schema("say")),
        ("TaskUpdated", _ev_schema("task.updated")),
        ("ClockReport", _ev_schema("clock.report")),
        ("ErrorPayload", _ev_schema("error")),
        ("LiveState", _ev_schema("live.state")),
        ("LiveTranscript", _ev_schema("live.transcript")),
        ("LiveActivity", _ev_schema("live.activity")),
        ("AXQuery", _ev_schema("ax.query")),
    ]

    for kotlin_class, raw_schema in mappings:
        schema = _unwrap_object_schema(spec, raw_schema)
        kt_fields = _parse_data_class_wire_fields(src, kotlin_class)
        schema_props = set(schema.get("properties", {}).keys())
        schema_req = set(schema.get("required", []))
        assert schema_req.issubset(kt_fields), f"{kotlin_class} missing required fields {schema_req - kt_fields}"
        assert kt_fields.issubset(schema_props), f"{kotlin_class} has unknown fields {kt_fields - schema_props}"
