"""The warning's critical path: nothing slow on it, and every hop from sentence end to the user hearing it timed."""
import json

from conftest import make_call, scenario

from server import metrics
from server.bridge import END_OF_SENTENCE_MS, Bridge
from server.main import device_delay_ms
from server.repository import InMemoryRepository
from server.risk_engine import Assessment

SPEAK_NOW = Assessment("SCAM", "digital_arrest", "pressure", ("AUTHORITY_CLAIM", "THREAT", "SECRECY_DEMAND"), 0.9)
VOICED = b"\x00\x10" * 800  # 100 ms, loud enough to count as speech
SILENT = b"\x00\x00" * 800


class SlowRepo(InMemoryRepository):
    """Records, at each cue-log save, whether the warning had already been asked for."""

    def __init__(self) -> None:
        super().__init__()
        self.spoken_before_save: list[bool] = []
        self.call = None

    async def add_cue_log(self, session_id: str, cue_type: str) -> None:
        self.spoken_before_save.append(bool(self.call and self.call.intervene_calls))
        await super().add_cue_log(session_id, cue_type)


async def test_the_cue_log_is_saved_after_the_warning_is_sent():
    repo = SlowRepo()
    call = await make_call(scenario("scam_digital_arrest_cbi"), repo=repo)
    repo.call = call
    await call.tools.assess(SPEAK_NOW)
    assert repo.spoken_before_save == [True, True, True], "a database write must never delay the warning"


async def test_the_report_still_includes_every_sign_saved_after_the_warning():
    call = await make_call(scenario("scam_digital_arrest_cbi"))
    await call.tools.assess(SPEAK_NOW)
    assert call.tools.report is not None
    assert len(await call.repo.session_cue_logs("s1")) == 3


async def test_a_warning_without_speech_still_saves_the_cue_log():
    call = await make_call(scenario("scam_digital_arrest_cbi"))
    await call.tools.assess(Assessment("LIKELY_SCAM", "digital_arrest", "pretext", ("AUTHORITY_CLAIM",), 0.8))
    assert call.tools.warned and len(await call.repo.session_cue_logs("s1")) == 1


def test_every_hop_is_reported_and_they_add_up():
    sid = "hops"
    metrics.clear(sid)
    for stage, at in [("speak_sentence_end", 10.0), ("speak_assessment_in", 11.1), ("speak_decision", 11.1001),
                      ("speak", 11.101), ("whisper_clip", 11.102), ("warning_sent", 11.105), ("warning_ack", 11.165)]:
        metrics.mark_at(sid, stage, at)
    metrics.note(sid, "device_ms", 80)
    metrics.note(sid, "cue_log_save_ms", 40)
    t = metrics.latency(sid)
    assert t["sentence_to_assessment_ms"] == 1100
    assert t["assessment_to_decision_ms"] == 0
    assert t["decision_to_send_ms"] == 5
    assert t["network_ms"] == 30  # half the 60 ms round trip
    assert t["device_ms"] == 80
    assert t["sentence_to_heard_ms"] == 1100 + 0 + 5 + 30 + 80
    assert t["cue_log_save_ms"] == 40, "reported, but not part of the path"
    metrics.clear(sid)
    assert metrics.latency(sid) == {}


def test_without_a_device_receipt_the_total_is_not_claimed():
    sid = "partial"
    metrics.clear(sid)
    for stage, at in [("speak_sentence_end", 1.0), ("speak_assessment_in", 2.0), ("speak_decision", 2.0),
                      ("whisper_clip", 2.01)]:
        metrics.mark_at(sid, stage, at)
    t = metrics.latency(sid)
    assert t["decision_to_send_ms"] == 10 and "sentence_to_heard_ms" not in t
    metrics.clear(sid)


async def test_the_bridge_marks_a_sentence_end_after_the_configured_silence(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(metrics, "now", lambda: clock[0])
    bridge = Bridge("se", _Leg(), _Leg())

    async def chunk(at: float, pcm: bytes) -> None:
        clock[0] = at
        await bridge.caller_audio(pcm)

    await chunk(0.0, VOICED)
    await chunk(0.1, VOICED)
    await chunk(0.2, SILENT)  # too short a pause
    assert bridge.sentence_end is None
    await chunk(0.3, VOICED)  # the last voiced chunk
    await chunk(0.3 + END_OF_SENTENCE_MS / 1000, SILENT)  # the silence has lasted long enough
    assert bridge.sentence_end == 0.3
    await chunk(9.0, VOICED)  # the next sentence starts; the last finished one is kept
    assert bridge.sentence_end == 0.3
    metrics.clear("se")


async def test_the_decision_to_speak_is_timed_from_the_assessment():
    call = await make_call(scenario("scam_digital_arrest_cbi"), session_id="timed")
    call.bridge.sentence_end = metrics.now()
    await call.tools.assess(SPEAK_NOW)
    stages = {stage for stage, _ in metrics.marks("timed")}
    assert {"speak_sentence_end", "speak_assessment_in", "speak_decision", "speak"} <= stages
    assert "cue_log_save_ms" in metrics.latency("timed")
    metrics.clear("timed")


def test_device_delay_is_accepted_only_as_a_sane_number():
    def msg(value: object) -> dict:
        return {"text": json.dumps({"type": "warning_received", "device_ms": value})}

    assert device_delay_ms(msg(85)) == 85
    assert device_delay_ms(msg(85.6)) == 86
    for bad in (-1, 10_001, "85", True, None, [85]):
        assert device_delay_ms(msg(bad)) is None
    assert device_delay_ms({"text": "not json"}) is None


class _Leg:
    async def write(self, kind: str, pcm: bytes) -> None:
        pass
