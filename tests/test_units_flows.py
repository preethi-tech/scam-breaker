"""Edge and error paths of the live-call flows and the report agent's model call, with fakes. No cloud, no network."""
import asyncio
import logging
import secrets
from types import SimpleNamespace

import pytest
from conftest import scenario
from fastapi.testclient import TestClient
from google.genai import types
from starlette.websockets import WebSocketDisconnect
from test_live_call import caller_id, drain, live, next_json
from test_units_server import FakeBridge, FakeRunner, gemini

from server import metrics, report_agent
from server.bridge import NUDGE
from server.config import settings
from server.guardian_agent import APP_NAME, GeminiLiveBackend
from server.live_call import reconnect, start_protection
from server.main import create_app
from server.mock_call_streamer import (
    CHUNK_BYTES,
    FRAME_TAGS,
    UiChannel,
    finish_call,
    run_scenario,
    start_call,
    stream_pcm,
    wait_for_assessments_to_settle,
)
from server.report_agent import Narration, build_prompt, narrate
from server.repository import InMemoryRepository
from server.risk_engine import Assessment


def make_client(tmp_path) -> TestClient:
    return TestClient(create_app(InMemoryRepository(), fixtures_dir=tmp_path, auth_required=False))


def until(ws, kind: str) -> dict:
    """The next JSON message of this type, skipping audio frames and other events."""
    while (message := next_json(ws))["type"] != kind:
        pass
    return message


# ---- sockets: errors a user's phone must survive ----

def test_a_one_device_call_that_cannot_start_says_so_by_class_name_only(monkeypatch, tmp_path):
    async def broken(*args, **kwargs):
        raise RuntimeError("secret detail from the guardian")

    monkeypatch.setattr("server.main.start_solo_call", broken)
    with make_client(tmp_path) as client, client.websocket_connect("/ws/ui/e1?solo=mic&backend=scripted") as user:
        message = next_json(user)
    assert message == {"type": "error", "message": "the guardian could not start (RuntimeError)"}


def test_a_live_call_that_cannot_start_tells_both_phones_without_the_details(monkeypatch, tmp_path):
    async def broken(*args, **kwargs):
        raise RuntimeError("secret detail from the guardian")

    monkeypatch.setattr("server.main.start_live_call", broken)
    with make_client(tmp_path) as client, client.websocket_connect("/ws/ui/e2?live=1&backend=scripted") as user:
        code = next_json(user)["code"]
        with client.websocket_connect(f"/ws/live-caller/{code}") as caller:
            caller_id(caller)
            caller_error = next_json(caller)
        user_error = until(user, "error")
    expected = "the guardian could not start (RuntimeError)"
    assert caller_error == {"type": "error", "message": expected}
    assert user_error == {"type": "error", "message": expected}


def test_a_mock_call_that_crashes_reports_the_class_and_still_closes_cleanly(monkeypatch, tmp_path, caplog):
    async def crash(*args, **kwargs):
        raise RuntimeError("words from the call")

    monkeypatch.setattr("server.main.run_scenario", crash)
    caplog.set_level(logging.INFO)
    with make_client(tmp_path) as client, client.websocket_connect("/ws/ui/e3") as user:
        with client.websocket_connect("/ws/mock-call/scam_digital_arrest_cbi?session_id=e3&backend=scripted&pace=0"):
            pass
        assert until(user, "error") == {"type": "error", "message": "mock call failed: RuntimeError"}
        assert until(user, "closed")["type"] == "closed"
    assert "words from the call" not in caplog.text and "mock call failed session=e3 error=RuntimeError" in caplog.text


def test_room_codes_never_collide_while_two_rooms_wait(monkeypatch, tmp_path):
    numbers = iter([7, 7, 8])  # the second room first draws the same number
    monkeypatch.setattr(secrets, "randbelow", lambda limit: next(numbers))
    with make_client(tmp_path) as client:
        with client.websocket_connect("/ws/ui/r1?live=1&backend=scripted") as first:
            with client.websocket_connect("/ws/ui/r2?live=1&backend=scripted") as second:
                assert next_json(first)["code"] == "000007"
                assert next_json(second)["code"] == "000008"


def test_a_used_room_code_cannot_be_used_again(tmp_path):
    with make_client(tmp_path) as client, client.websocket_connect("/ws/ui/r3?live=1&backend=scripted") as user:
        code = next_json(user)["code"]
        with client.websocket_connect(f"/ws/live-caller/{code}") as caller:
            caller_id(caller)
            assert next_json(caller)["type"] == "connected"
            with client.websocket_connect(f"/ws/live-caller/{code}") as second:
                message = next_json(second)
    assert message["type"] == "error" and "no protected call is waiting" in message["message"]


def test_control_messages_during_a_live_call_are_handled_or_ignored(monkeypatch, tmp_path):
    notes: list[tuple[str, int]] = []
    monkeypatch.setattr(metrics, "note", lambda session, name, ms: notes.append((name, ms)))
    with make_client(tmp_path) as client, client.websocket_connect("/ws/ui/c1?live=1&backend=scripted") as user:
        code = next_json(user)["code"]
        user.send_json({"type": "stop"})  # no call yet: ignored, not a crash
        with client.websocket_connect(f"/ws/live-caller/{code}") as caller:
            caller_id(caller)
            assert next_json(caller)["type"] == "connected"
            until(user, "started")
            user.send_json({"type": "warning_received", "device_ms": 37})
            user.send_json({"type": "warning_received", "device_ms": "fast"})  # not a number: not recorded
            user.send_json({"type": "not_a_scam"})
            assert until(user, "risk")["score"] == 0, "the user's reset reaches the screen"
            user.send_json({"type": "something_new"})  # unknown messages are ignored
            caller.send_json({"type": "something_new"})
            caller.send_json({"type": "hangup"})
            assert until(user, "ended")["outcome"] == "user_stopped"
    assert ("device_ms", 37) in notes and not any(ms == "fast" for _, ms in notes)


# ---- live call: protection edges ----

async def test_the_user_can_decline_protection_twice_and_accept_later(tmp_path):
    from server.live_call import protect_when_chosen

    call, channel, _, heard = await live(tmp_path, protect=False)
    task = asyncio.create_task(protect_when_chosen(call, timeout=5))
    for choice in (False, False, True):
        call.choices.put_nowait(choice)
    await task
    assert call.listening
    await call.bridge.caller_audio(b"\x11\x01" * 800)
    assert heard == [b"\x11\x01" * 800]


async def test_a_guardian_that_cannot_start_leaves_the_call_unprotected_and_says_so(tmp_path, caplog):
    call, channel, _, _ = await live(tmp_path, protect=False)

    async def refuse() -> None:
        raise OSError("no network: private detail")

    call.guardian.start = refuse  # type: ignore[method-assign]
    caplog.set_level(logging.INFO)
    assert await start_protection(call) is False
    assert not call.listening and call.bridge.guardian is None
    events = []
    while not channel.queue.empty():
        events.append(channel.queue.get_nowait())
    assert {"type": "protection", "state": "off"} in events
    assert "private detail" not in caplog.text and "guardian start failed session=live1 error=OSError" in caplog.text


async def test_protection_is_not_started_twice_or_after_the_call_ended(tmp_path):
    call, _, _, _ = await live(tmp_path)
    assert await start_protection(call) is True, "already listening"
    call.listening, call.finished = False, True
    assert await start_protection(call) is False, "the call is over"


async def test_reconnecting_stops_when_the_user_hangs_up_in_the_meantime(tmp_path):
    call, channel, _, _ = await live(tmp_path)
    attempts: list[bool] = []

    async def restart() -> bool:
        attempts.append(True)
        return True

    call.guardian.failed = "ConnectionClosedError"  # type: ignore[attr-defined]
    call.guardian.restart = restart  # type: ignore[attr-defined]
    call.hangup_requested.set()
    assert await reconnect(call, waits=(0.0, 0.0)) is False
    assert attempts == [], "the call is over: do not reopen a stream"


async def test_reconnecting_reports_active_after_a_second_try_works(tmp_path):
    call, channel, _, _ = await live(tmp_path)
    results = iter([False, True])

    async def restart() -> bool:
        return next(results)

    call.guardian.failed = "ConnectionClosedError"  # type: ignore[attr-defined]
    call.guardian.restart = restart  # type: ignore[attr-defined]
    drain(channel.queue)  # the "active" from starting protection
    assert await reconnect(call, waits=(0.0, 0.0)) is True
    events = []
    while not channel.queue.empty():
        events.append(channel.queue.get_nowait())
    states = [e["state"] for e in events if isinstance(e, dict) and e.get("type") == "protection"]
    assert states == ["paused", "active"]


# ---- mock calls: the streamer ----

def sample_scenario() -> dict:
    return scenario("scam_relative_new_number_hinglish")


async def test_a_recorded_nudge_is_wired_in_when_its_file_exists(tmp_path):
    (tmp_path / "nudge_hi.pcm").write_bytes(b"\x30\x03" * 400)
    channel = UiChannel()
    call = await start_call("n1", sample_scenario(), "scripted", "u1", InMemoryRepository(), channel, tmp_path)
    assert call.tools.nudge is not None and await call.tools.nudge() is True
    items = []
    while not channel.queue.empty():
        items.append(channel.queue.get_nowait())
    assert [i for i in items if isinstance(i, bytes) and i[0] == FRAME_TAGS[NUDGE]]


async def test_no_nudge_file_means_no_spoken_nudge(tmp_path):
    call = await start_call("n2", sample_scenario(), "scripted", "u1", InMemoryRepository(), UiChannel(), tmp_path)
    assert call.tools.nudge is None


async def test_a_call_already_hung_up_plays_nothing(tmp_path):
    channel = UiChannel()
    call = await start_call("n3", sample_scenario(), "scripted", "u1", InMemoryRepository(), channel, tmp_path)
    call.hangup_requested.set()
    await run_scenario(call, pace=0)
    events = []
    while not channel.queue.empty():
        events.append(channel.queue.get_nowait())
    assert not [e for e in events if isinstance(e, dict) and e["type"] == "script_line"]


async def test_audio_is_cut_into_100_ms_chunks_and_paced_only_in_real_time():
    sent: list[int] = []

    async def send(pcm: bytes) -> None:
        sent.append(len(pcm))

    pcm = b"\x01\x00" * (CHUNK_BYTES // 2 * 2 + 10)  # two full chunks and a remainder
    await stream_pcm(send, pcm, realtime=False)
    assert sent == [CHUNK_BYTES, CHUNK_BYTES, len(pcm) - 2 * CHUNK_BYTES]
    sent.clear()
    started = asyncio.get_running_loop().time()
    await stream_pcm(send, pcm, realtime=True)
    assert asyncio.get_running_loop().time() - started >= 0.29, "three chunks, 100 ms each"


async def test_settling_waits_until_assessments_stop_arriving():
    engine = SimpleNamespace(latest="first")
    tools = SimpleNamespace(engine=engine)
    started = asyncio.get_running_loop().time()

    async def keep_assessing() -> None:
        await asyncio.sleep(0.6)
        engine.latest = "second"

    task = asyncio.create_task(keep_assessing())
    await wait_for_assessments_to_settle(tools, quiet=1.0, limit=10.0)  # type: ignore[arg-type]
    await task
    assert asyncio.get_running_loop().time() - started >= 1.5, "the clock restarts when a new assessment arrives"


async def test_settling_gives_up_at_its_limit():
    engine = SimpleNamespace(latest=object())
    tools = SimpleNamespace(engine=engine)

    async def never_quiet() -> None:
        while True:
            engine.latest = object()
            await asyncio.sleep(0.1)

    task = asyncio.create_task(never_quiet())
    started = asyncio.get_running_loop().time()
    await wait_for_assessments_to_settle(tools, quiet=5.0, limit=1.0)  # type: ignore[arg-type]
    task.cancel()
    assert asyncio.get_running_loop().time() - started < 2.5


async def test_with_gemini_each_caller_line_is_sent_as_text_and_waited_for(monkeypatch, tmp_path):
    scn = scenario("genuine_courier_otp")
    call = await start_call("g1", scn, "scripted", "u1", InMemoryRepository(), UiChannel(), tmp_path)
    log: list[tuple[str, str]] = []

    class FakeGemini(GeminiLiveBackend):
        def __init__(self) -> None:  # no network, no session
            self.failed = None

        async def send_caller_text(self, text: str) -> None:
            log.append(("text", text))

        async def wait_turn_complete(self, timeout: float) -> bool:
            log.append(("wait", ""))
            return True

        async def end_user_turn(self) -> None:
            log.append(("user_turn_end", ""))

        async def close(self) -> None:
            return None

    settled: list[bool] = []

    async def settle(tools, quiet: float = 0, limit: float = 0) -> None:
        settled.append(True)

    monkeypatch.setattr("server.mock_call_streamer.wait_for_assessments_to_settle", settle)
    call.guardian = FakeGemini()
    await run_scenario(call, pace=0, show_script=False, realtime=False)
    caller_lines = [t["text"] for t in scn["turns"] if t["speaker"] == "caller"]
    assert [text for kind, text in log if kind == "text"] == caller_lines
    assert [kind for kind, _ in log].count("wait") == len(caller_lines)
    assert "user_turn_end" not in [kind for kind, _ in log], "only the scripted backend reports user turns"
    assert len(settled) == len(caller_lines) + 1, "after each line, and once more after the last"


# ---- the report agent's model call ----

class FakeSessions:
    async def create_session(self, app_name: str, user_id: str, session_id: str) -> SimpleNamespace:
        return SimpleNamespace(id=session_id)


def final_event(text: str | None) -> SimpleNamespace:
    content = SimpleNamespace(parts=[SimpleNamespace(text=text)]) if text is not None else None
    return SimpleNamespace(is_final_response=lambda: True, content=content)


def interim_event() -> SimpleNamespace:
    draft = SimpleNamespace(parts=[SimpleNamespace(text="draft")])
    return SimpleNamespace(is_final_response=lambda: False, content=draft)


def fake_model(monkeypatch, events: list, seen: dict) -> None:
    class FakeAgent:
        def __init__(self, **kwargs) -> None:
            seen["agent"] = kwargs

    class FakeRunner:
        def __init__(self, **kwargs) -> None:
            seen["runner"] = kwargs

        async def run_async(self, user_id: str, session_id: str, new_message: types.Content):
            seen["message"] = new_message
            for item in events:
                yield item

    monkeypatch.setattr(report_agent, "Agent", FakeAgent)
    monkeypatch.setattr(report_agent, "Runner", FakeRunner)
    monkeypatch.setattr(report_agent, "InMemorySessionService", FakeSessions)


GOOD = '{"complaint_summary": "A fake CBI call.", "family_message": "I got a scam call."}'


async def test_the_agent_gets_the_configured_model_a_schema_and_labels_only(monkeypatch):
    seen: dict = {}
    fake_model(monkeypatch, [final_event(GOOD)], seen)
    result = await narrate("digital_arrest", ["THREAT", "SECRECY_DEMAND"], "hi")
    assert result == Narration(complaint_summary="A fake CBI call.", family_message="I got a scam call.")
    assert seen["agent"]["model"] == settings.report_model and seen["agent"]["output_schema"] is Narration
    assert "no names" in seen["agent"]["instruction"].lower() or "no names" in seen["agent"]["instruction"]
    assert seen["message"].parts[0].text == build_prompt("digital_arrest", ["THREAT", "SECRECY_DEMAND"], "hi")


async def test_only_the_final_answer_is_used(monkeypatch):
    fake_model(monkeypatch, [interim_event(), final_event(GOOD), interim_event()], {})
    assert (await narrate("investment", ["LURE"], "en")).complaint_summary == "A fake CBI call."


@pytest.mark.parametrize("answer", ["not json", "{}", '{"complaint_summary": "only one field"}', "", None])
async def test_an_unusable_answer_gives_none_so_the_template_report_is_used(monkeypatch, answer):
    fake_model(monkeypatch, [final_event(answer)], {})
    assert await narrate("investment", ["LURE"], "en") is None


async def test_no_answer_at_all_gives_none(monkeypatch):
    fake_model(monkeypatch, [], {})
    assert await narrate(None, [], "en") is None


async def test_a_slow_model_is_given_up_on(monkeypatch):
    async def slow(*args):
        await asyncio.sleep(5)

    monkeypatch.setattr(report_agent, "_run", slow)
    monkeypatch.setattr(report_agent, "TIMEOUT_SECONDS", 0.05)
    assert await narrate("investment", ["LURE"], "en") is None


async def test_a_model_error_is_logged_by_class_only(monkeypatch, caplog):
    async def boom(*args):
        raise PermissionError("project secret detail")

    monkeypatch.setattr(report_agent, "_run", boom)
    caplog.set_level(logging.INFO)
    assert await narrate("investment", ["LURE"], "en") is None
    assert "report agent skipped error=PermissionError" in caplog.text and "secret detail" not in caplog.text


@pytest.mark.parametrize(("language", "named"), [
    ("hi", "Hindi"), ("ta", "Tamil"), ("en", "English"), ("hinglish", "simple Hindi"), ("xx", "English"),
])
def test_the_family_message_is_asked_for_in_the_users_language(language, named):
    assert named in build_prompt("investment", ["LURE"], language)


def test_an_unknown_kind_of_scam_is_labelled_unknown_never_blank():
    import json

    assert json.loads(build_prompt(None, [], "en"))["kind_of_scam"] == "unknown"


# ---- the last error branches ----

async def test_the_assess_tool_takes_a_valid_judgement_and_refuses_an_invalid_one():
    got: list[Assessment] = []

    async def on_assess(assessment: Assessment) -> str:
        got.append(assessment)
        return "none"

    backend = GeminiLiveBackend("g2", FakeBridge(), on_assess)  # type: ignore[arg-type]
    tool = backend._build_agent().tools[0]
    noted = await tool.func("SCAM", "digital_arrest", "pressure", ["THREAT"], 0.9, "NONE")
    assert noted == {"status": "noted"} and got[0].verdict == "SCAM" and got[0].evidence == ("THREAT",)
    refused = await tool.func("MAYBE", "digital_arrest", "pressure", ["THREAT"], 0.9, "NONE")
    assert refused == {"status": "invalid"} and len(got) == 1, "a malformed judgement never reaches the rules"


async def test_restarting_stops_the_old_stream_first():
    backend, _, _ = gemini(FakeRunner([], hang=True))
    await backend._sessions.create_session(app_name=APP_NAME, user_id="caller-leg", session_id="g1")
    old = asyncio.create_task(backend._receive())
    backend._task = old
    await asyncio.sleep(0)

    async def start() -> None:
        return None

    backend.start = start  # type: ignore[method-assign]
    assert await backend.restart() is True
    assert old.cancelled()


async def test_closing_before_any_stream_was_opened_is_fine():
    backend, _, queue = gemini(FakeRunner([]))
    await backend._sessions.create_session(app_name=APP_NAME, user_id="caller-leg", session_id="g1")
    await backend.close()
    assert queue.closed


async def test_finishing_a_call_twice_ends_it_once(tmp_path):
    channel = UiChannel()
    call = await start_call("f1", sample_scenario(), "scripted", "u1", InMemoryRepository(), channel, tmp_path)
    await finish_call(call)
    await finish_call(call)
    events = []
    while not channel.queue.empty():
        events.append(channel.queue.get_nowait())
    assert [e["type"] for e in events if isinstance(e, dict)].count("ended") == 1


def test_a_caller_who_leaves_before_saying_anything_only_uses_up_the_code(tmp_path):
    with make_client(tmp_path) as client, client.websocket_connect("/ws/ui/d1?live=1&backend=scripted") as user:
        code = next_json(user)["code"]
        with client.websocket_connect(f"/ws/live-caller/{code}"):
            pass
        with client.websocket_connect(f"/ws/live-caller/{code}") as again:
            assert next_json(again)["type"] == "error"


def test_when_the_protected_user_leaves_the_call_ends_for_the_caller_too(tmp_path):
    with make_client(tmp_path) as client:
        user_connection = client.websocket_connect("/ws/ui/d2?live=1&backend=scripted")
        user = user_connection.__enter__()
        code = next_json(user)["code"]
        with client.websocket_connect(f"/ws/live-caller/{code}") as caller:
            caller_id(caller)
            assert next_json(caller)["type"] == "connected"
            until(user, "started")
            user_connection.__exit__(None, None, None)  # the user closes the app
            assert until(caller, "ended")["type"] == "ended"


def test_a_failure_inside_a_live_call_is_logged_by_class_and_the_call_still_ends(monkeypatch, tmp_path, caplog):
    async def broken(*args, **kwargs):
        raise RuntimeError("words from the call")

    monkeypatch.setattr("server.main.watch_live_call", broken)
    caplog.set_level(logging.INFO)
    with make_client(tmp_path) as client, client.websocket_connect("/ws/ui/d3?live=1&backend=scripted") as user:
        code = next_json(user)["code"]
        with client.websocket_connect(f"/ws/live-caller/{code}") as caller:
            caller_id(caller)
            assert until(caller, "ended")["type"] == "ended"
        assert until(user, "ended")["type"] == "ended"
    assert "live call failed session=d3 error=RuntimeError" in caplog.text and "words from the call" not in caplog.text


def test_a_phone_that_hangs_up_during_a_mock_call_is_not_an_error(monkeypatch, tmp_path):
    async def disconnected(*args, **kwargs):
        raise WebSocketDisconnect()

    monkeypatch.setattr("server.main.run_scenario", disconnected)
    with make_client(tmp_path) as client, client.websocket_connect("/ws/ui/d4") as user:
        with client.websocket_connect("/ws/mock-call/scam_digital_arrest_cbi?session_id=d4&backend=scripted"):
            pass
        kinds = []
        while (event := next_json(user))["type"] != "closed":
            kinds.append(event["type"])
    assert "error" not in kinds
