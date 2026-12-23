"""Trilingual (Hindi Devanagari, Hinglish, English) command parsing, stop phrases, STT, prompts & SafetyGate."""

from __future__ import annotations

import asyncio

import pytest

from blueair import instant
from blueair.audio.stt import GeminiTranscription, OpenAITranscription, language_name, normalize_language
from blueair.audio.utterance import clean_transcript, is_stop
from blueair.brain.prompt import system_prompt
from blueair.commands import parse_line
from blueair.decide.fake import FakeDecider
from blueair.safety.gate import SafetyGate

from brain_host import as_brain_host


@pytest.mark.parametrize(
    ("phrase", "expected_kind", "expected_text"),
    [
        ("open Chrome", "open", "Chrome"),
        ("Chrome kholo", "open", "Chrome"),
        ("Chrome खोलो", "open", "Chrome"),
        ("kholo Notepad", "open", "Notepad"),
        ("खोलो Calculator", "open", "Calculator"),
        ("Notepad open karo", "open", "Notepad"),
        ("नोटपैड खोलो", "open", "नोटपैड"),
        ("amazon.com kholo", "open", "https://amazon.com"),
        ("github.com खोलो", "open", "https://github.com"),
        ("kripya Notepad kholo", "open", "Notepad"),
        ("कृपया Chrome खोलो", "open", "Chrome"),
        ("type hello", "type", "hello"),
        ("likho namaste", "type", "namaste"),
        ("लिखो नमस्ते", "type", "नमस्ते"),
        ('likho "hello dosto"', "type", "hello dosto"),
    ],
)
def test_trilingual_instant_open_and_type(phrase: str, expected_kind: str, expected_text: str) -> None:
    got = instant.match(phrase, platform="windows")
    assert got is not None
    assert got.kind == expected_kind
    assert got.text == expected_text
    lines = instant.plan(got, 1920, 1080, (960, 540))
    assert len(lines) == 1
    cmd = parse_line(lines[0])
    assert cmd.verb == expected_kind


@pytest.mark.parametrize(
    ("phrase", "expected_keys"),
    [
        ("naya tab kholo", ("control", "t")),
        ("नया टैब खोलो", ("control", "t")),
        ("peeche jao", ("alt", "left")),
        ("पीछे जाओ", ("alt", "left")),
        ("aage jao", ("alt", "right")),
        ("आगे बढ़ो", ("alt", "right")),
        ("page refresh karo", ("control", "r")),
        ("पेज रीफ्रेश करो", ("control", "r")),
        ("find karo", ("control", "f")),
        ("खोजो", ("control", "f")),
    ],
)
def test_trilingual_browser_shortcuts_require_browser_context(
    phrase: str, expected_keys: tuple[str, ...]
) -> None:
    # Allowed when frontmost/target app is a known browser
    got = instant.match(phrase, platform="windows", app="Google Chrome")
    assert got is not None
    assert got.kind == "press"
    assert got.keys == expected_keys
    assert instant.plan(got, 1280, 720) == ["press " + "+".join(expected_keys)]

    # Blocked from firing locally outside a browser (routed to planner instead)
    assert instant.match(phrase, platform="windows", app="Notepad") is None
    assert instant.match(phrase, platform="windows", app=None) is None


@pytest.mark.parametrize(
    ("phrase", "expected_keys"),
    [
        ("next tab", ("control", "tab")),
        ("undo karo", ("control", "z")),
        ("अंडू करो", ("control", "z")),
        ("tab band karo", ("control", "w")),
        ("टैब बंद करो", ("control", "w")),
        ("window band karo", ("control", "w")),
        ("विंडो बंद करो", ("control", "w")),
    ],
)
def test_trilingual_global_shortcuts(phrase: str, expected_keys: tuple[str, ...]) -> None:
    got = instant.match(phrase, platform="windows", app="Notepad")
    assert got is not None
    assert got.kind == "press"
    assert got.keys == expected_keys


@pytest.mark.parametrize(
    ("phrase", "expected_dy_sign"),
    [
        ("scroll down", 1),
        ("scroll up", -1),
        ("neeche scroll karo", 1),
        ("नीचे स्क्रॉल करो", 1),
        ("upar scroll karo", -1),
        ("ऊपर स्क्रॉल करो", -1),
        ("scroll नीचे करो", 1),
        ("ऊपर जाओ", -1),
    ],
)
def test_trilingual_scroll_and_click(phrase: str, expected_dy_sign: int) -> None:
    got = instant.match(phrase, platform="windows")
    assert got is not None
    assert got.kind == "scroll"
    assert (got.dy > 0) == (expected_dy_sign > 0)
    assert abs(got.dy) == instant.DEFAULT_NOTCHES * instant.NOTCH_PX

    click_single = instant.match("click karo")
    click_hi = instant.match("क्लिक करो")
    click_double = instant.match("double click karo")
    click_double_hi = instant.match("डबल क्लिक करो")
    click_right = instant.match("right click karo")
    click_right_hi = instant.match("राइट क्लिक करो")
    assert click_single == instant.Intent("click", count=1, button="left")
    assert click_hi == instant.Intent("click", count=1, button="left")
    assert click_double == instant.Intent("click", count=2)
    assert click_double_hi == instant.Intent("click", count=2)
    assert click_right == instant.Intent("click", button="right")
    assert click_right_hi == instant.Intent("click", button="right")


@pytest.mark.parametrize(
    "multi_clause_phrase",
    [
        "Chrome kholo aur Gmail check karo",
        "Chrome खोलो और Gmail खोलो",
        "Notepad kholo phir save karo",
        "open Chrome ke baad search karo",
        "Chrome खोलो फिर बंद करो",
        "open Safari and check mail",
        "open Chrome then scroll down",
        "likho reply aur send karo",
    ],
)
def test_multi_clause_trilingual_phrases_route_to_model(multi_clause_phrase: str) -> None:
    assert instant.match(multi_clause_phrase, platform="windows", app="Chrome") is None


@pytest.mark.parametrize(
    "stop_phrase",
    [
        "stop",
        "stop it",
        "hey blue air stop",
        "ruko",
        "ruk jao",
        "band karo",
        "band kardo",
        "roko",
        "mat karo",
        "chhodo",
        "rehne do",
        "bas karo",
        "stop karo",
        "cancel karo",
        "kripya band karo",
        "bhai ruko",
        "रुको",
        "बंद करो",
        "रुक जाओ",
        "रोको",
        "मत करो",
        "बस करो",
        "छोड़ो",
        "रहने दो",
        "कृपया रुको",
        "[BLANK_AUDIO] रुको",
    ],
)
def test_trilingual_stop_utterances(stop_phrase: str) -> None:
    assert clean_transcript("[BLANK_AUDIO] रुको") == "रुको"
    assert is_stop(stop_phrase) is True


@pytest.mark.parametrize(
    "non_stop_phrase",
    [
        "stop the timer",
        "Chrome mein video band karo",
        "ruko mat aage badho",
        "टाइमर बंद मत करो",
        "tab band karo",
    ],
)
def test_non_stop_utterances_not_intercepted(non_stop_phrase: str) -> None:
    assert is_stop(non_stop_phrase) is False


def test_stt_language_normalization_and_prompts() -> None:
    assert normalize_language("auto") == ""
    assert normalize_language("") == ""
    assert normalize_language("en-US") == "en"
    assert normalize_language("hi") == "hi"
    assert normalize_language("hi_IN") == "hi"
    assert normalize_language("hinglish") == "hinglish"
    assert normalize_language("hi-Latn") == "hinglish"
    assert normalize_language("hi_latn") == "hinglish"
    assert language_name("hi") == "Hindi"
    assert language_name("hinglish") == "Hinglish"

    oa = OpenAITranscription("gpt-4o-mini-transcribe", "sk-test", "https://api.openai.com/v1", language="hinglish")
    assert oa.form()["language"] == "hi"

    gem = GeminiTranscription("gemini-3.5-flash-lite", "AIza-test", "https://generativelanguage.googleapis.com/v1beta", language="hinglish")
    assert "Hinglish" in gem.prompt
    assert "Devanagari" in gem.prompt
    assert "Romanized" in gem.prompt


def test_prompt_system_prompt_supports_trilingual_and_android() -> None:
    base = system_prompt(platform="windows")
    assert "Hindi" in base and "Hinglish" in base and "English" in base
    assert "command words above in English" in base

    hi_prompt = system_prompt(platform="windows", language="hi")
    assert "Language: the user speaks Hindi." in hi_prompt

    hinglish_prompt = system_prompt(platform="windows", language="hinglish")
    assert "Language: the user speaks Hinglish." in hinglish_prompt

    android_prompt = system_prompt(platform="linux", is_android=True)
    assert "Android client guidance" in android_prompt


def test_trilingual_instant_commands_still_pass_through_safety_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    as_brain_host(monkeypatch, "windows")
    gate = SafetyGate(FakeDecider({"risk": 0}), platform="windows", confirmations=True)

    async def check_line(line: str, task: str) -> str:
        cmd = parse_line(line)
        assessment = await gate.assess(cmd, None, f"Task: {task}")
        verdict = await gate.finalize(cmd, assessment)
        return verdict.action

    # Close tab / window via Hinglish or Devanagari triggers close confirmation.
    close_intent = instant.match("टैब बंद करो", platform="windows", app="Chrome")
    assert close_intent is not None
    close_line = instant.plan(close_intent, 1280, 720)[0]
    assert asyncio.run(check_line(close_line, "टैब बंद करो")) == "confirm"

    # Dangerous shell text or self-launch typed via Hindi `लिखो` / Hinglish `likho` stays denied.
    danger_intent = instant.match('likho "rm -rf /"')
    assert danger_intent is not None
    danger_line = instant.plan(danger_intent, 1280, 720)[0]
    assert asyncio.run(check_line(danger_line, 'likho "rm -rf /"')) == "deny"

    self_launch = instant.match('लिखो "blueair run --live --yes-live"')
    assert self_launch is not None
    self_line = instant.plan(self_launch, 1280, 720)[0]
    assert asyncio.run(check_line(self_line, "self launch")) == "deny"
