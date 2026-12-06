"""Unit tests for the small pieces: message parsing, token checks, log redaction, the mock bank, the scripted
verdict rules and the Gemini wrapper (driven by fakes). No cloud, no network."""
import asyncio
import logging
from types import SimpleNamespace

import firebase_admin
import pytest
from conftest import FakeLeg
from fastapi.testclient import TestClient
from firebase_admin import auth
from google.genai import types

from server import guardian_agent, logging_filter, mock_bank_api
from server.bridge import Bridge
from server.config import settings
from server.guardian_agent import (
    APP_NAME,
    CALLER_MIME,
    SCRIPTED_WEIGHTS,
    GeminiLiveBackend,
    ScriptedBackend,
    create_backend,
    scripted_assessment,
    warm_up,
)
from server.main import (
    MAX_DEVICE_DELAY_MS,
    client_message,
    create_app,
    device_delay_ms,
    protect_choice,
    verify_firebase_token,
)
from server.repository import InMemoryRepository
from server.risk_engine import CUE_TYPES, Assessment

# ---- WebSocket message parsing ----

@pytest.mark.parametrize(("message", "expected"), [
    ({"bytes": b"\x01\x02"}, (b"\x01\x02", None)),
    ({"text": '{"type": "hangup"}'}, (None, "hangup")),
    ({"text": '{"type": "stop", "extra": 1}'}, (None, "stop")),
    ({"bytes": b"", "text": '{"type": "stop"}'}, (None, "stop")),
    ({"text": "not json"}, (None, None)),
    ({"text": "[1, 2]"}, (None, None)),
    ({"text": '{"type": 5}'}, (None, None)),
    ({"text": ""}, (None, None)),
    ({}, (None, None)),
])
def test_client_message_splits_audio_from_control_and_ignores_junk(message, expected):
    assert client_message(message) == expected


@pytest.mark.parametrize(("text", "protect"), [
    ('{"type": "protect", "on": false}', False),
    ('{"type": "protect", "on": true}', True),
    ('{"type": "protect"}', True),
    ('{"type": "protect", "on": null}', True),
    ('{"type": "protect", "on": 0}', True),
    ("not json", True),
    ("[false]", True),
    ("", True),
])
def test_only_an_explicit_false_turns_protection_off(text, protect):
    assert protect_choice({"text": text}) is protect


@pytest.mark.parametrize(("text", "delay"), [
    ('{"device_ms": 112}', 112),
    ('{"device_ms": 41.6}', 42),
    ('{"device_ms": 0}', 0),
    (f'{{"device_ms": {MAX_DEVICE_DELAY_MS}}}', MAX_DEVICE_DELAY_MS),
    (f'{{"device_ms": {MAX_DEVICE_DELAY_MS + 1}}}', None),
    ('{"device_ms": -1}', None),
    ('{"device_ms": true}', None),
    ('{"device_ms": "5"}', None),
    ('{"other": 5}', None),
    ("not json", None),
    ("[1]", None),
])
def test_the_device_delay_is_trusted_only_inside_a_sane_range(text, delay):
    assert device_delay_ms({"text": text}) == delay


# ---- sign-in token check ----

async def test_a_token_is_checked_with_firebase_and_the_app_is_set_up_once(monkeypatch):
    started: list[dict] = []

    def no_app_yet() -> None:
        raise ValueError("no default app")

    monkeypatch.setattr(firebase_admin, "get_app", no_app_yet)
    monkeypatch.setattr(firebase_admin, "initialize_app", lambda options: started.append(options))
    monkeypatch.setattr(auth, "verify_id_token", lambda token: {"uid": f"uid-of-{token}"})
    assert await verify_firebase_token("abc") == "uid-of-abc"
    assert started == [{"projectId": settings.project}]


async def test_an_existing_firebase_app_is_reused(monkeypatch):
    started: list[dict] = []
    monkeypatch.setattr(firebase_admin, "get_app", lambda: object())
    monkeypatch.setattr(firebase_admin, "initialize_app", lambda options: started.append(options))
    monkeypatch.setattr(auth, "verify_id_token", lambda token: {"uid": "u9"})
    assert await verify_firebase_token("t") == "u9"
    assert started == []


async def test_a_rejected_token_raises_for_the_caller_to_turn_into_a_401(monkeypatch):
    def reject(token: str) -> dict:
        raise ValueError("expired")

    monkeypatch.setattr(firebase_admin, "get_app", lambda: object())
    monkeypatch.setattr(auth, "verify_id_token", reject)
    with pytest.raises(ValueError):
        await verify_firebase_token("old")


# ---- startup ----

def make_client(tmp_path, **options) -> TestClient:
    return TestClient(create_app(InMemoryRepository(), fixtures_dir=tmp_path, auth_required=False, **options))


def test_the_guardian_is_warmed_up_at_startup_with_the_configured_model(monkeypatch, tmp_path):
    warmed: list[str] = []
    monkeypatch.setattr("server.main.warm_up", warmed.append)
    with make_client(tmp_path, warm_guardian=True) as client:
        assert client.get("/healthz").status_code == 200
    assert warmed == [settings.live_model]


def test_a_failed_warm_up_does_not_stop_the_app(monkeypatch, tmp_path, caplog):
    def broken(model: str) -> None:
        raise RuntimeError("no credentials: private detail")

    monkeypatch.setattr("server.main.warm_up", broken)
    caplog.set_level(logging.WARNING)
    with make_client(tmp_path, warm_guardian=True) as client:
        assert client.get("/healthz").status_code == 200
    assert "warm-up skipped error=RuntimeError" in caplog.text and "private detail" not in caplog.text


def test_no_warm_up_by_default(monkeypatch, tmp_path):
    monkeypatch.setattr("server.main.warm_up", lambda model: pytest.fail("must not warm up"))
    with make_client(tmp_path) as client:
        assert client.get("/healthz").status_code == 200


def test_an_unknown_alert_is_a_404(tmp_path):
    with make_client(tmp_path) as client:
        assert client.get("/api/alerts/does-not-exist").status_code == 404


# ---- the mock bank ----

async def test_the_bank_stand_in_records_what_it_is_sent():
    before = len(mock_bank_api._alerts)
    await mock_bank_api.send_alert({"session_id": "s1", "cue_types": ["THREAT"], "scenario": "digital_arrest"})
    stored = mock_bank_api._alerts[-1]
    assert len(mock_bank_api._alerts) == before + 1
    assert stored["session_id"] == "s1" and stored["cue_types"] == ["THREAT"] and stored["id"] and stored["received_at"]


def test_the_bank_http_api_accepts_and_lists_alerts(tmp_path):
    with make_client(tmp_path) as client:
        posted = client.post("/mock-bank/alerts", json={"session_id": "http1", "cue_types": ["URGENCY"]})
        assert posted.status_code == 200 and posted.json()["session_id"] == "http1"
        listed = client.get("/mock-bank/alerts").json()
        assert any(alert["session_id"] == "http1" for alert in listed)
        assert client.post("/mock-bank/alerts", json={"session_id": "x"}).status_code == 422


# ---- log redaction ----

def record(name: str, msg: str, args=None) -> logging.LogRecord:
    return logging.LogRecord(name, logging.INFO, __file__, 1, msg, args, None)


@pytest.mark.parametrize(("value", "scrubbed"), [
    (None, None),
    (True, True),
    (7, 7),
    (2.5, 2.5),
    ("short", "short"),
    ("x" * 40, "x" * 40),
    ("x" * 41, logging_filter.REDACTED),
    (b"\x00" * 12, "<12 bytes>"),
    (bytearray(3), "<3 bytes>"),
    (memoryview(b"abcd"), "<4 bytes>"),
])
def test_log_arguments_are_scrubbed_by_type_and_length(value, scrubbed):
    assert logging_filter._scrub(value) == scrubbed


def test_long_strings_and_bytes_never_reach_our_own_log_lines():
    out = logging_filter.redact(record("scambreaker.tools", "got %s %s", ("w" * 100, b"\x01" * 9)))
    assert out.getMessage() == f"got {logging_filter.REDACTED} <9 bytes>"


def test_dict_arguments_are_scrubbed_too():
    out = logging_filter.redact(record("scambreaker.x", "%(a)s %(b)s", {"a": "k" * 90, "b": "ok"}))
    assert out.args == {"a": logging_filter.REDACTED, "b": "ok"}


def test_a_long_model_event_is_replaced_entirely_but_a_short_one_is_kept():
    long_event = logging_filter.redact(record("google_adk.runner", "heard: " + "words " * 30))
    assert long_event.getMessage() == f"{logging_filter.REDACTED} model event"
    short_event = logging_filter.redact(record("google.genai.live", "connected"))
    assert short_event.getMessage() == "connected"


def test_a_malformed_model_record_becomes_a_placeholder_not_a_crash():
    bad = record("websockets.client", "needs %s and %s", ("only one",))
    assert logging_filter.redact(bad).getMessage() == f"{logging_filter.REDACTED} model event"


def test_our_own_loggers_with_no_arguments_pass_through_untouched():
    out = logging_filter.redact(record("scambreaker.tools", "reset session=s1"))
    assert out.getMessage() == "reset session=s1"


def test_installing_the_filter_twice_adds_one_handler():
    logging_filter.install()
    handlers = len(logging.getLogger(logging_filter.OUR_LOGGER).handlers)
    logging_filter.install()
    assert len(logging.getLogger(logging_filter.OUR_LOGGER).handlers) == handlers >= 1


# ---- the scripted verdict rules ----

@pytest.mark.parametrize(("heard", "verdict", "stage", "named"), [
    ([], "NORMAL", "opening", "none"),
    (["URGENCY"], "UNCLEAR", "pressure", "none"),
    (["LURE"], "UNCLEAR", "pretext", "none"),
    (["AUTHORITY_CLAIM", "THREAT"], "LIKELY_SCAM", "pressure", "digital_arrest"),
    (["THREAT", "SECRECY_DEMAND", "AUTHORITY_CLAIM"], "SCAM", "pressure", "digital_arrest"),
    (["MONEY_MOVEMENT"], "UNCLEAR", "extraction", "none"),
    (["MONEY_MOVEMENT", "SECRECY_DEMAND"], "LIKELY_SCAM", "extraction", "digital_arrest"),
    (["MONEY_MOVEMENT", "SECRECY_DEMAND", "URGENCY"], "SCAM", "extraction", "digital_arrest"),
    (["CREDENTIAL_REQUEST", "REMOTE_ACCESS", "THREAT"], "SCAM", "extraction", "digital_arrest"),
])
def test_scripted_verdicts_follow_the_weights_and_stage_rules(heard, verdict, stage, named):
    assessment = scripted_assessment(heard, "digital_arrest")
    assert (assessment.verdict, assessment.stage, assessment.scenario) == (verdict, stage, named)
    assert assessment.evidence == tuple(heard)


def test_a_repeated_tactic_counts_once_in_the_score():
    once = scripted_assessment(["URGENCY"], "x")
    twice = scripted_assessment(["URGENCY", "URGENCY"], "x")
    assert once.verdict == twice.verdict == "UNCLEAR"


def test_every_tactic_has_a_weight_and_the_user_response_is_carried_through():
    assert set(SCRIPTED_WEIGHTS) == set(CUE_TYPES)
    assert scripted_assessment(["THREAT"], "x", "COMPLYING").user_response == "COMPLYING"


def scripted(turns: list[dict], scenario: str = "digital_arrest") -> tuple[ScriptedBackend, list[Assessment]]:
    got: list[Assessment] = []

    async def on_assess(assessment: Assessment) -> str:
        got.append(assessment)
        return "none"

    backend = ScriptedBackend({"turns": turns, "scenario": scenario}, Bridge("t", FakeLeg(), FakeLeg()), on_assess)
    return backend, got


async def test_a_tactic_below_the_minimum_confidence_is_not_heard():
    backend, got = scripted([{"speaker": "caller", "cues": [["THREAT", settings.min_confidence - 0.01]]}])
    await backend.end_caller_turn()
    assert got[0].evidence == () and got[0].verdict == "NORMAL"


async def test_a_tactic_heard_again_is_not_listed_twice():
    cue = ["THREAT", 0.9]
    backend, got = scripted([{"speaker": "caller", "cues": [cue]}, {"speaker": "caller", "cues": [cue]}])
    await backend.end_caller_turn()
    await backend.end_caller_turn()
    assert got[1].evidence == ("THREAT",)


async def test_turns_past_the_script_report_nothing_more():
    backend, got = scripted([{"speaker": "caller", "cues": [["THREAT", 0.9]]}])
    await backend.end_caller_turn()
    await backend.end_caller_turn()
    await backend.end_user_turn()
    assert len(got) == 1


async def test_only_a_labelled_user_response_is_reported():
    backend, got = scripted([
        {"speaker": "caller", "cues": []},
        {"speaker": "user", "cues": []},
        {"speaker": "user", "cues": [], "response": "VERIFYING"},
    ])
    await backend.end_user_turn()
    assert got == [], "no label: nothing to report"
    await backend.end_user_turn()
    assert [a.user_response for a in got] == ["VERIFYING"]


async def test_the_scripted_backend_ignores_audio_and_text_and_starts_instantly():
    backend, got = scripted([])
    await backend.start()
    await backend.send_caller_audio(b"\x00" * 10)
    await backend.send_caller_text("anything")
    assert got == []


def test_a_backend_name_must_be_known_and_the_scripted_one_needs_a_scenario():
    bridge = Bridge("t", FakeLeg(), FakeLeg())

    async def on_assess(assessment: Assessment) -> str:
        return "none"

    with pytest.raises(ValueError, match="needs a scenario"):
        create_backend("scripted", session_id="t", bridge=bridge, on_assess=on_assess)
    with pytest.raises(ValueError, match="unknown GUARDIAN_BACKEND"):
        create_backend("openai", session_id="t", bridge=bridge, on_assess=on_assess)


# ---- warm-up ----

def test_warm_up_builds_both_clients(monkeypatch):
    built: list[str] = []

    class FakeModel:
        @property
        def api_client(self) -> str:
            built.append("api")
            return "client"

        @property
        def _live_api_client(self) -> str:
            built.append("live")
            return "live client"

    monkeypatch.setattr(guardian_agent, "shared_model", lambda name: FakeModel())
    warm_up("any-model")
    assert built == ["api", "live"]


def test_warm_up_fails_loudly_if_adk_renames_its_internals(monkeypatch):
    monkeypatch.setattr(guardian_agent, "shared_model", lambda name: SimpleNamespace(api_client=object()))
    with pytest.raises(AttributeError):
        warm_up("any-model")


# ---- the Gemini wrapper, driven by a fake stream ----

class FakeBridge:
    def __init__(self) -> None:
        self.audio: list[bytes] = []
        self.turns = 0

    async def model_audio(self, pcm: bytes) -> None:
        self.audio.append(pcm)

    def model_turn_complete(self) -> None:
        self.turns += 1


class FakeQueue:
    def __init__(self) -> None:
        self.sent: list[tuple[str, object]] = []
        self.closed = False

    def send_realtime(self, blob: types.Blob) -> None:
        self.sent.append(("audio", blob))

    def send_content(self, content: types.Content) -> None:
        self.sent.append(("text", content))

    def close(self) -> None:
        self.closed = True


class FakeRunner:
    def __init__(self, events: list, error: Exception | None = None, hang: bool = False) -> None:
        self.events, self.error, self.hang, self.kwargs = events, error, hang, {}

    async def run_live(self, **kwargs):
        self.kwargs = kwargs
        for item in self.events:
            yield item
        if self.error:
            raise self.error
        if self.hang:
            await asyncio.Event().wait()


def stream_event(*, audio: bytes | None = None, text: str | None = None, usage=None, done: bool = False):
    parts = []
    if audio is not None:
        parts.append(SimpleNamespace(inline_data=SimpleNamespace(data=audio)))
    if text is not None:
        parts.append(SimpleNamespace(inline_data=None, text=text))
    content = SimpleNamespace(parts=parts) if parts else None
    return SimpleNamespace(usage_metadata=usage, content=content, turn_complete=done)


def gemini(runner: FakeRunner) -> tuple[GeminiLiveBackend, FakeBridge, FakeQueue]:
    async def on_assess(assessment: Assessment) -> str:
        return "none"

    bridge = FakeBridge()
    backend = GeminiLiveBackend("g1", bridge, on_assess)  # type: ignore[arg-type]
    queue = FakeQueue()
    backend._queue = queue  # type: ignore[assignment]
    backend._runner = runner  # type: ignore[assignment]
    return backend, bridge, queue


async def test_model_audio_goes_to_the_bridge_and_its_text_is_dropped():
    backend, bridge, _ = gemini(FakeRunner([
        stream_event(audio=b"AUDIO", text="the model wrote something about the call"),
        stream_event(done=True),
    ]))
    await backend._receive()
    assert bridge.audio == [b"AUDIO"] and bridge.turns == 1
    assert backend._turn_done.is_set() and backend.failed is None


async def test_the_stream_is_opened_for_this_session_with_the_zero_storage_config():
    runner = FakeRunner([])
    backend, _, queue = gemini(runner)
    await backend._receive()
    assert runner.kwargs["session_id"] == "g1" and runner.kwargs["user_id"] == "caller-leg"
    assert runner.kwargs["live_request_queue"] is queue
    assert runner.kwargs["run_config"].save_live_blob is False


async def test_token_usage_is_counted_with_missing_numbers_as_zero():
    usage = SimpleNamespace(prompt_token_count=10, candidates_token_count=None, thoughts_token_count=3)
    backend, _, _ = gemini(FakeRunner([stream_event(usage=usage)]))
    await backend._receive()
    assert backend.usage == [(10, 0, 3)]


async def test_a_dropped_stream_records_only_the_error_class(caplog):
    caplog.set_level(logging.INFO)
    backend, _, _ = gemini(FakeRunner([], error=ConnectionError("caller said: my OTP is 123456")))
    await backend._receive()
    assert backend.failed == "ConnectionError" and backend._turn_done.is_set()
    assert "123456" not in caplog.text and "live stream ended session=g1 error=ConnectionError" in caplog.text


async def test_cancelling_the_stream_is_not_a_failure():
    backend, _, _ = gemini(FakeRunner([], hang=True))
    task = asyncio.create_task(backend._receive())
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert backend.failed is None


async def test_caller_audio_and_text_are_queued_for_the_model():
    backend, _, queue = gemini(FakeRunner([]))
    await backend.send_caller_audio(b"\x01\x02")
    await backend.send_caller_text("INTERVENE en")
    (kind_a, blob), (kind_t, content) = queue.sent
    assert (kind_a, blob.data, blob.mime_type) == ("audio", b"\x01\x02", CALLER_MIME)
    assert kind_t == "text" and content.role == "user" and content.parts[0].text == "INTERVENE en"


async def test_the_gemini_backend_leaves_turn_ends_to_the_model():
    backend, _, queue = gemini(FakeRunner([]))
    assert await backend.end_caller_turn() is None and await backend.end_user_turn() is None
    assert queue.sent == []


async def test_waiting_for_a_turn_succeeds_times_out_or_reports_a_dead_stream():
    backend, _, _ = gemini(FakeRunner([]))
    assert not await backend.wait_turn_complete(0.01), "no turn finished in time"
    asyncio.get_running_loop().call_later(0.01, backend._turn_done.set)
    assert await backend.wait_turn_complete(1.0)
    backend.failed = "OSError"
    backend._turn_done.set()
    assert not await backend.wait_turn_complete(1.0), "the stream died: not a clean end"


async def test_closing_stops_the_stream_and_forgets_the_session():
    backend, _, queue = gemini(FakeRunner([], hang=True))
    await backend._sessions.create_session(app_name=APP_NAME, user_id="caller-leg", session_id="g1")
    backend._task = asyncio.create_task(backend._receive())
    await asyncio.sleep(0)
    await backend.close()
    assert queue.closed and backend._task.cancelled()
    assert await backend._sessions.get_session(app_name=APP_NAME, user_id="caller-leg", session_id="g1") is None


async def test_starting_creates_the_session_and_begins_receiving(monkeypatch):
    backend, _, _ = gemini(FakeRunner([stream_event(done=True)]))
    monkeypatch.setattr(guardian_agent, "Runner", lambda **kwargs: FakeRunner([stream_event(done=True)]))
    await backend.start()
    await asyncio.wait_for(backend._turn_done.wait(), 1.0)
    assert await backend._sessions.get_session(app_name=APP_NAME, user_id="caller-leg", session_id="g1") is not None
    await backend.close()
