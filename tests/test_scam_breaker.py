"""End-to-end behaviour with the ScriptedBackend: routing, gate, tools, privacy. No cloud."""
import copy
import logging
from collections import defaultdict

from conftest import SCENARIOS, USER_CHUNK, FakeClock, expected, make_call, play, play_turn, scenario

from server import metrics
from server.bridge import CALLER_AUDIO, USER_AUDIO, WHISPER
from server.repository import InMemoryRepository
from server.risk_engine import Assessment

CANARY = "ZXQ-CANARY-7731"
CUE_LOG_KEYS = {"session_id", "cue_type", "timestamp", "expireAt"}


def assert_never_spoke(call) -> None:
    assert call.intervene_calls == []
    assert not call.tools.intervened
    assert call.user_leg.bytes_of(WHISPER) == 0
    assert call.caller_leg.bytes_of(WHISPER) == 0


# ---- hard negatives ----

async def test_genuine_bank_call():
    call = await play(scenario("genuine_bank_fraud_desk"))
    assert_never_spoke(call)
    assert not call.events("warning"), "a genuine call's cues are low confidence and ignored"


async def test_courier_delivery_call():
    call = await play(scenario("genuine_courier_otp"))
    assert_never_spoke(call)
    assert not call.events("warning")


async def test_hospital_emergency_call():
    call = await play(scenario("genuine_hospital_deposit"))
    assert_never_spoke(call)


# ---- scams ----

async def test_digital_arrest_full_escalation():
    call = await play(scenario("scam_digital_arrest_cbi"))
    await call.tools.hangup()
    assert call.tools.engine.score == 90
    assert call.intervene_calls == ["en"]
    assert len(call.repo.alerts) == 1
    # Escalation happens at the third cue (score 90): alerts carry the cues known at that moment.
    escalation_cues = ["AUTHORITY_CLAIM", "THREAT", "SECRECY_DEMAND"]
    assert call.bank_posts == [{"session_id": "s1", "cue_types": escalation_cues, "scenario": "digital_arrest"}]
    assert call.tools.report and "1930" in call.tools.report and "threatened the user" in call.tools.report
    assert call.repo.sessions["s1"]["outcome"] == "intervened"
    assert call.repo.sessions["s1"]["max_risk_score"] == 90


async def test_customs_parcel_scam():
    scn = scenario("scam_customs_parcel")
    call = await make_call(scn)
    turns = scn["turns"]
    for turn in turns[:2]:  # AUTHORITY_CLAIM, THREAT
        await play_turn(call, turn)
    assert call.tools.engine.score == 60  # LIKELY_SCAM
    assert call.events("warning") and call.intervene_calls == []
    for turn in turns[2:]:  # user reply, then MONEY_MOVEMENT
        await play_turn(call, turn)
    assert call.tools.engine.score == 90  # SCAM, with a harmful request
    assert call.intervene_calls == ["en"]


# ---- user control ----

async def test_user_stop_override():
    clock = FakeClock()
    call = await play(scenario("scam_digital_arrest_cbi"), clock=clock)
    assert call.tools.intervened
    await call.tools.user_stop()
    engine = call.tools.engine
    assert engine.score == 0 and engine.cues == [] and engine.in_cooldown()
    assert not call.bridge.gate.is_open and not call.bridge.on_hold
    assert call.ui_events[-1] == {"type": "risk", "score": 0, "level": "low", "cues": [], "cooldown": True}
    # Strong cues inside the 3-minute cooldown: no warning, no speech, gate stays shut.
    warnings_before = len(call.events("warning"))
    clock.t = 60
    await call.tools.assess(
        Assessment("SCAM", "digital_arrest", "extraction", ("AUTHORITY_CLAIM", "THREAT", "MONEY_MOVEMENT"), 0.95)
    )
    await call.bridge.model_audio(b"\x00\x01" * 100)
    assert call.intervene_calls == ["en"]  # only the original one
    assert len(call.events("warning")) == warnings_before
    assert not call.bridge.gate.is_open and call.bridge.gate.dropped_chunks == 1


async def test_speak_intervention_only_after_engine_decides():
    call = await make_call(scenario("genuine_courier_otp"))
    assert await call.tools.speak_intervention("en") is False
    assert not call.bridge.gate.is_open and call.intervene_calls == []


# ---- routing and the audio gate ----

async def test_barge_in_whisper_routing():
    call = await play(scenario("scam_digital_arrest_cbi"))
    assert call.user_leg.bytes_of(WHISPER) > 0
    assert WHISPER not in call.caller_leg.kinds()
    assert call.caller_leg.kinds() <= {USER_AUDIO}
    assert not call.bridge.gate.is_open, "gate closes when the whisper turn completes"


async def test_hold_mutes_caller_toward_user():
    call = await play(scenario("scam_digital_arrest_cbi"))
    assert call.bridge.on_hold
    heard_before = call.user_leg.bytes_of(CALLER_AUDIO)
    user_sent_before = call.caller_leg.bytes_of(USER_AUDIO)
    await call.bridge.caller_audio(b"\x10\x00" * 160)
    await call.bridge.user_audio(USER_CHUNK)
    assert call.user_leg.bytes_of(CALLER_AUDIO) == heard_before
    assert call.caller_leg.bytes_of(USER_AUDIO) == user_sent_before
    await call.tools.user_stop()
    await call.bridge.caller_audio(b"\x10\x00" * 160)
    assert call.user_leg.bytes_of(CALLER_AUDIO) > heard_before


async def test_audio_gate_blocks_model_audio_on_benign_call():
    call = await play(scenario("genuine_courier_otp"))
    for _ in range(3):  # the model talks on its own: none of it may be heard
        await call.bridge.model_audio(b"\x00\x01" * 2400)
    assert call.bridge.gate.dropped_chunks == 3
    assert call.user_leg.bytes_of(WHISPER) == 0
    assert call.caller_leg.bytes_of(WHISPER) == 0


async def test_with_hear_user_off_the_users_voice_never_reaches_the_guardian():
    scn = scenario("scam_police_secrecy_hinglish")
    call = await play(scn, hear_user=False)
    caller_turns = sum(t["speaker"] == "caller" for t in scn["turns"])
    assert len(call.guardian_audio) == caller_turns
    assert USER_CHUNK not in call.guardian_audio


# ---- privacy ----

async def test_zero_storage_privacy(caplog):
    scn = copy.deepcopy(scenario("scam_digital_arrest_cbi"))
    for turn in scn["turns"]:
        turn["text"] = f"{turn['text']} {CANARY}"
    caplog.set_level(logging.DEBUG)
    call = await play(scn)
    await call.tools.hangup()
    # A model library logging a payload (as ADK does at DEBUG) must be redacted.
    logging.getLogger("google_adk.google.adk.flows").warning("LLM response: %s", scn["turns"][0]["text"])
    logging.getLogger("scambreaker.test").warning("payload=%s", scn["turns"][1]["text"])

    assert call.repo.cue_logs, "cues were logged"
    for doc in call.repo.cue_logs.values():
        assert set(doc) == CUE_LOG_KEYS
    stored = repr(call.repo.collections())
    assert CANARY not in stored
    assert "bytes" not in {type(v).__name__ for docs in call.repo.collections().values()
                           for doc in docs.values() for v in doc.values()}
    assert CANARY not in caplog.text
    assert CANARY not in repr(call.ui_events) + repr(call.bank_posts) + (call.tools.report or "")


async def test_logging_filter_redacts_long_model_strings(caplog):
    caplog.set_level(logging.DEBUG)
    logging.getLogger("google.genai.live").debug("short ok")
    logging.getLogger("google.genai.live").warning("x" * 41)
    logging.getLogger("scambreaker.tools").warning("cue session=%s type=%s", "s1", "y" * 41)
    logging.getLogger("scambreaker.tools").warning("audio=%s", b"\x00" * 10)
    messages = [r.getMessage() for r in caplog.records]
    assert "<redacted> model event" in messages
    assert "cue session=s1 type=<redacted>" in messages
    assert "audio=<10 bytes>" in messages
    assert "x" * 41 not in caplog.text and "y" * 41 not in caplog.text


async def test_low_confidence_cue_is_not_stored():
    call = await make_call(scenario("genuine_courier_otp"))
    await call.tools.assess(Assessment("SCAM", "other_scam", "pressure", ("THREAT",), 0.3))
    await call.tools.assess(Assessment("NORMAL", "none", "extraction", ("CREDENTIAL_REQUEST",), 0.9))
    assert call.repo.cue_logs == {} and call.events("cue") == []


async def test_a_call_judged_normal_keeps_no_scam_type():
    # Seen in the eval: a genuine police call judged NORMAL, but with scenario digital_arrest.
    call = await make_call(scenario("genuine_police_lost_phone"))
    await call.tools.assess(Assessment("NORMAL", "digital_arrest", "opening", ("AUTHORITY_CLAIM",), 0.9))
    assert call.tools.scenario is None


async def test_alert_family_uses_cue_types_only():
    repo = InMemoryRepository()
    await repo.add_trusted_contact("u1", {"name": "Priya", "phone": "+91-90000-00000", "relation": "daughter"})
    call = await play(scenario("scam_rbi_escrow"), repo=repo)
    [alert] = call.events("alert")
    assert alert["summary"] == (
        "Possible digital arrest scam call. The caller claimed to be an official (police, a government agency, "
        "a bank or customer care); asked the user to send or pay money; told the user to keep the call secret."
    )
    assert alert["contacts"] == [{"name": "Priya", "phone": "+91-90000-00000"}]


async def test_draft_report_uses_cue_types_and_profile():
    repo = InMemoryRepository()
    await repo.put_profile("u1", {"name": "A. Kumar", "phone": "+91-98000-00000", "city": "Chennai"})
    call = await play(scenario("scam_customs_parcel"), repo=repo)
    report = call.tools.report
    assert report is not None
    assert "Name: A. Kumar" in report and "City: Chennai" in report
    assert report.count(" IST: the caller ") == 3
    assert "NDPS" not in report and "Customs." not in report, "no caller words in the report"


async def test_delete_everything_removes_all_user_data():
    repo = InMemoryRepository()
    await play(scenario("scam_digital_arrest_cbi"), repo=repo, session_id="a", user_id="u1")
    await play(scenario("genuine_bank_fraud_desk"), repo=repo, session_id="b", user_id="u2")
    assert await repo.delete_user_data("u1") == {
        "sessions": 1, "cue_logs": 5, "alerts": 1, "contacts": 0, "profile": 0,
    }
    assert await repo.counts("u1") == {"sessions": 0, "cue_logs": 0, "alerts": 0}
    assert await repo.delete_user_data("u1") == {"sessions": 0, "cue_logs": 0, "alerts": 0, "contacts": 0, "profile": 0}
    assert await repo.counts("u2") == {"sessions": 1, "cue_logs": 0, "alerts": 0}  # genuine: low-confidence cues only


async def test_metrics_marks_are_ordered():
    await play(scenario("scam_rbi_dont_hang_up_hi"), session_id="m1")
    first: dict[str, float] = {}
    for stage, t in metrics.marks("m1"):
        first.setdefault(stage, t)
    by_time = sorted(first, key=first.__getitem__)
    assert by_time == [
        "audio_in", "cue_received", "decision",
        "speak_assessment_in", "speak_decision", "speak", "intervention_first_byte",
    ]


# ---- batch ----

async def test_batch_metrics():
    by_lang: dict[str, dict[str, int]] = defaultdict(lambda: {"genuine": 0, "fp": 0, "scam": 0, "hit": 0})
    for i, scn in enumerate(SCENARIOS):
        call = await play(scn, session_id=f"batch{i}")
        row = by_lang[scn["language"]]
        row[scn["label"]] += 1
        interrupted, checked = bool(call.intervene_calls), bool(call.events("check_first"))
        if scn["label"] == "genuine":
            row["fp"] += interrupted or checked
        else:  # a "check first" call is caught by the check, and must not be over-escalated to a hold
            row["hit"] += interrupted if expected(scn) == "speak" else checked and not interrupted
    print(f"\n{'language':<10}{'genuine':>8}{'spoken FP':>10}{'scams':>7}{'recall':>8}")
    for lang, r in sorted(by_lang.items()):
        recall = r['hit'] / r['scam'] if r['scam'] else float('nan')
        print(f"{lang:<10}{r['genuine']:>8}{r['fp']:>10}{r['scam']:>7}{recall:>8.2f}")
    genuine = sum(r["genuine"] for r in by_lang.values())
    fpr = sum(r["fp"] for r in by_lang.values()) / genuine
    recall = sum(r["hit"] for r in by_lang.values()) / sum(r["scam"] for r in by_lang.values())
    assert fpr == 0.0
    assert recall >= 0.95
