"""Mock call streamer: audio fixtures, notice, routing, text fallback. Synthetic PCM, scripted backend, no cloud."""
from pathlib import Path

import pytest
from conftest import scenario

from server import metrics
from server.bridge import CALLER_AUDIO, NOTICE, USER_AUDIO, WHISPER
from server.mock_call_streamer import (
    FRAME_TAGS,
    TRAILING_SILENCE,
    ActiveCall,
    UiChannel,
    finish_call,
    run_scenario,
    start_call,
    turn_fixture,
)
from server.repository import InMemoryRepository

CALLER_PCM = b"\x11\x01" * 4000  # 0.25 s, recognisable byte pattern
USER_PCM = b"\x22\x02" * 4000
NOTICE_PCM = b"\x33\x03" * 800
WHISPER_PCM = b"\x44\x04" * 2400  # 0.1 s at 24 kHz


def write_fixtures(root: Path, scn: dict, intervention_lang: str = "en") -> None:
    for index, turn in enumerate(scn["turns"]):
        path = turn_fixture(root, scn["id"], index, turn["speaker"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(CALLER_PCM if turn["speaker"] == "caller" else USER_PCM)
    for lang in ("en", "hi"):
        (root / f"notice_{lang}.pcm").write_bytes(NOTICE_PCM)
    (root / f"intervention_{intervention_lang}.pcm").write_bytes(WHISPER_PCM)


async def run(scn: dict, fixtures: Path) -> tuple[ActiveCall, list, list[bytes]]:
    channel = UiChannel()
    call = await start_call("m1", scn, "scripted", "u1", InMemoryRepository(), channel, fixtures)
    heard_by_guardian: list[bytes] = []
    original = call.guardian.send_caller_audio

    async def record(pcm: bytes) -> None:
        heard_by_guardian.append(pcm)
        await original(pcm)

    call.guardian.send_caller_audio = record  # type: ignore[method-assign]
    await run_scenario(call, pace=0, realtime=False)
    await finish_call(call)
    items = []
    while (item := channel.queue.get_nowait()) is not None:
        items.append(item)
    return call, items, heard_by_guardian


def frames(items: list, kind: str) -> list[bytes]:
    return [i[1:] for i in items if isinstance(i, bytes) and i[0] == FRAME_TAGS[kind]]


def events(items: list, kind: str) -> list[dict]:
    return [i for i in items if isinstance(i, dict) and i["type"] == kind]


async def test_mock_call_runs_end_to_end_scripted(tmp_path):
    scn = scenario("scam_digital_arrest_cbi")
    write_fixtures(tmp_path, scn)
    call, items, _ = await run(scn, tmp_path)
    assert events(items, "started")[0]["input"] == "audio"
    per_turn = ("script_line", "risk", "cue", "assessment")
    kinds = [i["type"] for i in items if isinstance(i, dict) and i["type"] not in per_turn]
    assert kinds == ["started", "notice", "warning", "intervention", "alert", "ended", "closed"]
    assert call.tools.engine.score == 90
    assert b"".join(frames(items, WHISPER)) == WHISPER_PCM, "the recorded intervention is what the user hears"


async def test_notice_plays_to_both_legs(tmp_path):
    scn = scenario("genuine_courier_otp")
    write_fixtures(tmp_path, scn)
    call, items, _ = await run(scn, tmp_path)
    assert b"".join(frames(items, NOTICE)) == NOTICE_PCM * 2  # English, then Hindi
    assert call.caller_leg.received[NOTICE] == len(NOTICE_PCM) * 2
    assert events(items, "notice")[0]["audio"] is True


@pytest.fixture
def turns_apart(monkeypatch):
    """A clock on which every chunk arrives a second after the last, as turns do when the call plays in real time:
    one side is always quiet while the other talks, so the guardian gets each side's audio unmixed."""
    ticks = iter(range(10**6))
    monkeypatch.setattr(metrics, "now", lambda: float(next(ticks)))


async def test_the_guardian_hears_both_sides_and_the_user_hears_the_caller(tmp_path, turns_apart):
    scn = scenario("genuine_courier_otp")  # no escalation, so no hold
    write_fixtures(tmp_path, scn)
    call, items, heard = await run(scn, tmp_path)
    expected = b"".join(
        (CALLER_PCM if t["speaker"] == "caller" else USER_PCM) + TRAILING_SILENCE for t in scn["turns"]
    )
    assert b"".join(heard) == expected, "the whole call, both sides, in turn order"
    caller_turns = sum(t["speaker"] == "caller" for t in scn["turns"])
    assert b"".join(frames(items, CALLER_AUDIO)) == (CALLER_PCM + TRAILING_SILENCE) * caller_turns
    assert CALLER_AUDIO not in call.caller_leg.received


async def test_user_audio_reaches_the_caller(tmp_path, turns_apart):
    scn = scenario("genuine_courier_otp")
    write_fixtures(tmp_path, scn)
    call, _, _ = await run(scn, tmp_path)
    user_turns = sum(t["speaker"] == "user" for t in scn["turns"])
    assert call.caller_leg.received[USER_AUDIO] == (len(USER_PCM) + len(TRAILING_SILENCE)) * user_turns


async def test_hold_stops_caller_audio_to_user_and_whisper_never_reaches_caller(tmp_path):
    scn = scenario("scam_digital_arrest_cbi")
    write_fixtures(tmp_path, scn)
    call, items, _ = await run(scn, tmp_path)
    first_whisper = next(n for n, i in enumerate(items) if isinstance(i, bytes) and i[0] == FRAME_TAGS[WHISPER])
    after = items[first_whisper:]
    assert not frames(after, CALLER_AUDIO), "caller audio is muted toward the user once the intervention starts"
    assert WHISPER not in call.caller_leg.received
    assert CALLER_AUDIO not in call.caller_leg.received


async def test_text_injection_fallback_when_fixture_missing(tmp_path):
    scn = scenario("scam_customs_parcel")
    call, items, heard = await run(scn, tmp_path)  # empty folder
    assert events(items, "started")[0]["input"] == "text"
    assert events(items, "notice")[0]["audio"] is False
    assert heard == [] and not frames(items, CALLER_AUDIO)
    assert call.tools.intervened, "the scripted guardian still escalates without audio"
    assert frames(items, WHISPER), "falls back to the chime when no recorded intervention exists"


async def test_hinglish_call_uses_the_hindi_intervention(tmp_path):
    scn = scenario("scam_police_secrecy_hinglish")
    write_fixtures(tmp_path, scn, intervention_lang="hi")
    _, items, _ = await run(scn, tmp_path)
    assert b"".join(frames(items, WHISPER)) == WHISPER_PCM
