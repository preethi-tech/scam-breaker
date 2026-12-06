"""Live two-device calls: routing, what the caller's screen may see, rooms and sockets. Scripted backend, no cloud."""
import asyncio
import audioop
import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from server.bridge import CALLER_AUDIO, NOTICE, USER_AUDIO, WHISPER
from server.live_call import (
    LiveCallerLeg,
    caller_number,
    caller_view,
    protect_when_chosen,
    reconnect,
    start_live_call,
    start_protection,
    start_solo_call,
    watch_live_call,
)
from server.main import create_app
from server.mock_call_streamer import FRAME_TAGS, UiChannel, finish_call
from server.repository import InMemoryRepository
from server.risk_engine import Assessment

CALLER_PCM = b"\x11\x01" * 800  # 100 ms at 16 kHz
USER_PCM = b"\x22\x02" * 800
# A confident SCAM verdict with two kinds of coercion: the engine speaks.
ESCALATE = Assessment("SCAM", "digital_arrest", "pressure", ("AUTHORITY_CLAIM", "THREAT", "SECRECY_DEMAND"), 0.9)


def drain(queue: asyncio.Queue) -> list:
    items = []
    while not queue.empty():
        items.append(queue.get_nowait())
    return items


def frames(items: list, kind: str) -> list[bytes]:
    return [i[1:] for i in items if isinstance(i, bytes) and i[0] == FRAME_TAGS[kind]]


async def live(tmp_path, protect: bool = True, number: str | None = None):
    channel, leg = UiChannel(), LiveCallerLeg()
    call = await start_live_call(
        "live1", "en", "scripted", "u1", InMemoryRepository(), channel, leg, tmp_path, number
    )
    if protect:
        await start_protection(call)
    heard: list[bytes] = []
    original = call.guardian.send_caller_audio

    async def record(pcm: bytes) -> None:
        heard.append(pcm)
        await original(pcm)

    call.guardian.send_caller_audio = record  # type: ignore[method-assign]
    return call, channel, leg, heard


async def test_live_routing_matches_the_phone_bridge(tmp_path):
    call, channel, leg, heard = await live(tmp_path)
    call.bridge.hear_user = True
    await call.bridge.caller_audio(CALLER_PCM)  # the user has not spoken yet: the caller is heard at once
    await call.bridge.user_audio(USER_PCM)  # both now talk at once: the guardian gets the two summed
    await call.bridge.caller_audio(CALLER_PCM)
    to_user, to_caller = drain(channel.queue), drain(leg.queue)
    assert heard == [CALLER_PCM, audioop.add(CALLER_PCM, USER_PCM, 2)], "the guardian hears the whole call"
    assert frames(to_user, CALLER_AUDIO) == [CALLER_PCM, CALLER_PCM], "the user hears the caller"
    assert frames(to_caller, USER_AUDIO) == [USER_PCM], "the caller hears the user"
    assert USER_PCM not in frames(to_user, USER_AUDIO), "the user is not echoed back"
    started = next(e for e in to_user if isinstance(e, dict) and e["type"] == "started")
    assert (started["input"], started["scenario_id"]) == ("mic", "live")


async def test_whisper_reaches_the_user_only_and_the_caller_just_hears_a_hold(tmp_path):
    call, channel, leg, _ = await live(tmp_path)
    drain(channel.queue), drain(leg.queue)
    await call.tools.assess(ESCALATE)
    await call.bridge.caller_audio(CALLER_PCM)  # the scammer keeps talking during the hold
    await call.bridge.user_audio(USER_PCM)
    to_user, to_caller = drain(channel.queue), drain(leg.queue)
    assert frames(to_user, WHISPER), "the user hears the whisper"
    assert not frames(to_user, CALLER_AUDIO), "caller audio is muted toward the user on hold"
    assert to_caller == [{"type": "hold"}], "the caller gets only the hold: no whisper, no risk, no cues, no audio"
    assert WHISPER not in leg.received

    await call.tools.user_stop()
    assert drain(leg.queue) == [{"type": "resumed"}]
    await finish_call(call)
    assert drain(leg.queue) == [{"type": "ended"}]


NOTICE_PCM = b"\x33\x03" * 800


async def test_nothing_reaches_the_guardian_until_protection_starts(tmp_path):
    call, channel, leg, heard = await live(tmp_path, protect=False, number="+919876543210")
    await call.bridge.caller_audio(CALLER_PCM)
    to_user = drain(channel.queue)
    assert heard == [], "no caller audio reaches the guardian before the phone says protect"
    assert frames(to_user, CALLER_AUDIO) == [CALLER_PCM], "the call itself goes on"
    assert {"type": "incoming", "number": "+919876543210"} in to_user, "the user's phone is told who is calling"
    assert drain(leg.queue) == [], "the caller is told nothing"
    await start_protection(call)
    await call.bridge.caller_audio(CALLER_PCM)
    assert heard == [CALLER_PCM]


async def test_a_saved_contact_is_not_protected_until_the_user_asks(tmp_path):
    (tmp_path / "notice_en.pcm").write_bytes(NOTICE_PCM)
    call, channel, leg, heard = await live(tmp_path, protect=False)
    drain(channel.queue)
    task = asyncio.create_task(protect_when_chosen(call, timeout=5))
    call.choices.put_nowait(False)  # the phone found the number in its contacts
    await asyncio.sleep(0.05)
    assert drain(channel.queue) == [{"type": "protection", "state": "not_protected"}]
    await call.bridge.caller_audio(CALLER_PCM)
    assert heard == [], "a saved contact's call is not listened to"

    call.choices.put_nowait(True)  # the user taps "Protect this call"
    await task
    to_user = drain(channel.queue)
    assert {"type": "protection", "state": "active"} in to_user
    assert frames(to_user, NOTICE) == [NOTICE_PCM], "the user hears that protection is on"
    assert frames(drain(leg.queue), NOTICE) == [], "the caller never does"
    await call.bridge.caller_audio(CALLER_PCM)
    assert heard == [CALLER_PCM]


async def test_an_unknown_number_is_protected_and_so_is_a_call_the_phone_never_answers_for(tmp_path):
    for answer in (True, None):
        call, channel, _, _ = await live(tmp_path, protect=False)
        if answer is not None:
            call.choices.put_nowait(answer)
        await protect_when_chosen(call, timeout=0.05)
        assert call.listening
        assert {"type": "protection", "state": "active"} in drain(channel.queue)


async def test_a_call_never_protected_ends_as_not_protected(tmp_path):
    call, channel, _, _ = await live(tmp_path, protect=False)
    await finish_call(call)
    ended = next(e for e in drain(channel.queue) if isinstance(e, dict) and e["type"] == "ended")
    assert ended["outcome"] == "not_protected"


def test_caller_id_is_read_from_the_first_message_and_anything_else_is_unknown():
    cid = lambda number: json.dumps({"type": "caller_id", "number": number})  # noqa: E731
    assert caller_number(cid("+91 98765-43210")) == "+919876543210"
    assert caller_number(cid("(044) 2345 6789")) == "04423456789"
    for bad in (cid("12345"), cid("call me"), cid(9876543210), cid("+91" + "9" * 20), '{"type": "ready"}', "[1]", "x",
                None):
        assert caller_number(bad) is None, bad


def test_caller_view_hides_everything_but_hold_resume_and_end():
    hidden = [
        {"type": "risk", "score": 55, "level": "medium", "cues": ["THREAT"], "cooldown": False},
        {"type": "cue", "cue_type": "THREAT", "confidence": 0.9},
        {"type": "assessment", "verdict": "SCAM", "scenario": "digital_arrest", "stage": "pressure", "confidence": 0.9},
        {"type": "warning", "score": 55},
        {"type": "alert", "alert_id": "a", "summary": "s", "cue_types": [], "contacts": []},
        {"type": "started", "input": "mic"},
        {"type": "protection", "state": "paused"},
        {"type": "incoming", "number": "+919876543210"},
    ]
    assert all(caller_view(e) is None for e in hidden)


async def test_a_forgotten_call_ends_itself(tmp_path):
    call, *_ = await live(tmp_path)
    assert await watch_live_call(call, max_seconds=0.5) == "time_limit"
    call.hangup_requested.set()
    assert await watch_live_call(call) == "hangup"


class FlakyGuardian:
    """A guardian whose stream has died; `restart` succeeds after `fails` failed attempts."""

    def __init__(self, fails: int) -> None:
        self.failed: str | None = "ConnectionClosedError"
        self.fails = fails
        self.attempts = 0

    async def restart(self) -> bool:
        self.attempts += 1
        if self.attempts <= self.fails:
            return False
        self.failed = None
        return True


def protection(items: list) -> list[str]:
    return [i["state"] for i in items if isinstance(i, dict) and i["type"] == "protection"]


async def test_a_dead_guardian_pauses_protection_then_reconnects(tmp_path):
    call, channel, *_ = await live(tmp_path)
    drain(channel.queue)  # protection started: "active" already sent
    call.guardian = FlakyGuardian(fails=1)  # type: ignore[assignment]
    assert await reconnect(call, waits=(0, 0, 0))
    assert protection(drain(channel.queue)) == ["paused", "active"]
    assert call.guardian.attempts == 2


async def test_protection_is_reported_off_when_reconnecting_keeps_failing(tmp_path):
    call, channel, *_ = await live(tmp_path)
    drain(channel.queue)  # protection started: "active" already sent
    call.guardian = FlakyGuardian(fails=99)  # type: ignore[assignment]
    assert not await reconnect(call, waits=(0, 0, 0))
    assert protection(drain(channel.queue)) == ["paused", "off"]
    assert call.guardian.attempts == 3


async def test_the_call_goes_on_while_protection_is_off(tmp_path):
    call, channel, *_ = await live(tmp_path)
    drain(channel.queue)
    call.guardian.failed = "ConnectionClosedError"  # the scripted guardian cannot restart
    assert await watch_live_call(call, max_seconds=1.5) == "time_limit", "losing the guardian never ends the call"
    assert protection(drain(channel.queue)) == ["paused", "off"], "and the user is told once"


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(InMemoryRepository(), fixtures_dir=tmp_path, auth_required=False)) as c:
        yield c


def next_json(ws) -> dict:
    while True:
        message = ws.receive()
        if message.get("text") is not None:
            return json.loads(message["text"])


def next_bytes(ws) -> bytes:
    while True:
        message = ws.receive()
        if message.get("bytes") is not None:
            return message["bytes"]


def caller_id(caller, number: str = "+91 98765 43210") -> None:
    caller.send_json({"type": "caller_id", "number": number})


def test_the_users_phone_is_told_the_caller_id_and_chooses_protection_over_the_socket(tmp_path):
    (tmp_path / "notice_en.pcm").write_bytes(NOTICE_PCM)
    app = create_app(InMemoryRepository(), fixtures_dir=tmp_path, auth_required=False)
    with TestClient(app) as client, client.websocket_connect("/ws/ui/s6?live=1&backend=scripted") as user:
        code = next_json(user)["code"]
        with client.websocket_connect(f"/ws/live-caller/{code}") as caller:
            caller_id(caller)
            assert next_json(caller) == {"type": "connected", "language": "en"}
            assert next_json(user)["type"] == "started"
            assert next_json(user) == {"type": "incoming", "number": "+919876543210"}
            user.send_json({"type": "protect", "on": False})
            assert next_json(user) == {"type": "protection", "state": "not_protected"}
            user.send_json({"type": "protect", "on": True})
            assert next_json(user) == {"type": "protection", "state": "active"}
            assert next_bytes(user) == bytes([FRAME_TAGS[NOTICE]]) + NOTICE_PCM
            caller.send_json({"type": "hangup"})


def test_two_devices_talk_through_a_room(client):
    with client.websocket_connect("/ws/ui/s1?live=1&backend=scripted&language=hi") as user:
        room = next_json(user)
        assert room["type"] == "room" and len(room["code"]) == 6 and room["code"].isdigit()
        with client.websocket_connect(f"/ws/live-caller/{room['code']}") as caller:
            caller_id(caller)
            assert next_json(caller) == {"type": "connected", "language": "hi"}
            assert next_json(user)["type"] == "started"
            caller.send_bytes(CALLER_PCM)
            assert next_bytes(user) == bytes([FRAME_TAGS[CALLER_AUDIO]]) + CALLER_PCM
            user.send_bytes(USER_PCM)
            assert next_bytes(caller) == bytes([FRAME_TAGS[USER_AUDIO]]) + USER_PCM
            caller.send_json({"type": "hangup"})
            assert next_json(caller) == {"type": "ended"}
        kinds = []
        while (event := next_json(user))["type"] != "closed":
            kinds.append(event["type"])
        assert "ended" in kinds
        assert event["mock_caller_received"] == {USER_AUDIO: len(USER_PCM)}, "the caller got the user's voice only"


def test_a_room_code_works_once_and_unknown_codes_are_refused(client):
    with client.websocket_connect("/ws/ui/s2?live=1&backend=scripted") as user:
        code = next_json(user)["code"]
        with client.websocket_connect(f"/ws/live-caller/{code}") as caller:
            caller_id(caller)
            assert next_json(caller)["type"] == "connected"
            with client.websocket_connect(f"/ws/live-caller/{code}") as intruder:
                assert next_json(intruder)["type"] == "error"
            caller.send_json({"type": "hangup"})
    with client.websocket_connect("/ws/live-caller/000000") as stranger:
        assert next_json(stranger)["type"] == "error"


def test_the_user_hanging_up_ends_the_live_call(client):
    with client.websocket_connect("/ws/ui/s3?live=1&backend=scripted") as user:
        code = next_json(user)["code"]
        with client.websocket_connect(f"/ws/live-caller/{code}") as caller:
            caller_id(caller)
            next_json(caller)
            user.send_json({"type": "hangup"})
            assert next_json(caller) == {"type": "ended"}


def test_live_room_rejects_unknown_language_or_backend(client):
    with client.websocket_connect("/ws/ui/s4?live=1&language=fr") as user:
        assert next_json(user)["type"] == "error"
    with client.websocket_connect("/ws/ui/s5?live=1&backend=other") as user:
        assert next_json(user)["type"] == "error"


def test_live_caller_needs_sign_in_when_auth_is_on(tmp_path):
    app = create_app(InMemoryRepository(), fixtures_dir=tmp_path, auth_required=True)
    with TestClient(app) as client, client.websocket_connect("/ws/live-caller/123456") as caller:
        with pytest.raises(WebSocketDisconnect) as closed:
            caller.receive_json()
        assert closed.value.code == 4401


# ---- one-device tests: live mic, or a recording the phone decodes and streams ----

async def test_one_device_audio_reaches_the_guardian_and_is_never_echoed_back(tmp_path):
    channel = UiChannel()
    call = await start_solo_call("solo1", "mic", "en", "scripted", "u1", InMemoryRepository(), channel, tmp_path)
    heard: list[bytes] = []
    original = call.guardian.send_caller_audio

    async def record(pcm: bytes) -> None:
        heard.append(pcm)
        await original(pcm)

    call.guardian.send_caller_audio = record  # type: ignore[method-assign]
    started = next(e for e in drain(channel.queue) if isinstance(e, dict) and e["type"] == "started")
    assert started["input"] == "solo_mic"
    await call.bridge.caller_audio(CALLER_PCM)
    assert heard == [CALLER_PCM], "Gemini hears the phone's own mic as the caller"
    await call.tools.assess(ESCALATE)
    to_user = drain(channel.queue)
    assert not frames(to_user, CALLER_AUDIO), "the phone never gets its own audio back"
    assert frames(to_user, WHISPER), "but it does get the warning"


def test_one_device_mic_test_over_the_socket(client):
    with client.websocket_connect("/ws/ui/solo2?solo=mic&backend=scripted&language=ta") as phone:
        started = next_json(phone)
        assert (started["type"], started["input"], started["language"]) == ("started", "solo_mic", "ta")
        phone.send_bytes(CALLER_PCM)
        phone.send_json({"type": "hangup"})
        kinds = []
        while (event := next_json(phone))["type"] != "closed":
            kinds.append(event["type"])
        assert "ended" in kinds


def test_an_uploaded_recording_is_reported_as_a_file(client):
    with client.websocket_connect("/ws/ui/solo3?solo=file&backend=scripted") as phone:
        assert next_json(phone)["input"] == "file"
        phone.send_json({"type": "hangup"})


def test_one_device_mode_rejects_unknown_sources_and_mixing_with_a_room(client):
    with client.websocket_connect("/ws/ui/solo4?solo=camera") as phone:
        assert next_json(phone)["type"] == "error"
    with client.websocket_connect("/ws/ui/solo5?solo=mic&live=1") as phone:
        assert next_json(phone)["type"] == "error"
