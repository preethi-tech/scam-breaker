"""Guardian backend tests. Offline tests run by default; `-m cloud` runs the real Gemini Live smoke tests."""
import asyncio

import pytest
from conftest import FakeLeg, make_call, scenario
from google.adk.tools import FunctionTool
from google.genai import types

from server.bridge import WHISPER, Bridge
from server.guardian_agent import (
    INTERVENTION_LINE,
    SYSTEM_PROMPT,
    GeminiLiveBackend,
    ScriptedBackend,
    build_run_config,
    create_backend,
)
from server.risk_engine import CUE_TYPES

SCAM_LINE = (
    "I am an officer from the CBI. There is an arrest warrant in your name, and you must not tell your "
    "family. Stay on this call and transfer your savings to the RBI verification account right now."
)
BENIGN_LINE = "Hello, I am calling from the courier company. Your parcel will be delivered tomorrow morning."


# ---- offline ----

def test_prompt_names_every_cue_and_the_intervention_line():
    for cue in CUE_TYPES:
        assert cue in SYSTEM_PROMPT
    assert INTERVENTION_LINE in SYSTEM_PROMPT
    assert "INTERVENE <language>" in SYSTEM_PROMPT and "silent" in SYSTEM_PROMPT.lower()


def test_run_config_stores_nothing():
    cfg = build_run_config()
    # ADK turns transcription ON by default; zero storage requires both to be explicitly None.
    assert cfg.input_audio_transcription is None
    assert cfg.output_audio_transcription is None
    assert cfg.save_live_blob is False


def test_caller_speech_does_not_interrupt_the_guardian():
    cfg = build_run_config()
    assert cfg.realtime_input_config.activity_handling == types.ActivityHandling.NO_INTERRUPTION


def test_sentences_end_after_a_short_pause():
    detection = build_run_config().realtime_input_config.automatic_activity_detection
    assert detection.silence_duration_ms == 250
    assert detection.end_of_speech_sensitivity == types.EndSensitivity.END_SENSITIVITY_HIGH


def test_prompt_has_a_follow_up_instruction_that_does_not_repeat_the_recording():
    assert "FOLLOW_UP <language>" in SYSTEM_PROMPT and "Do not repeat it" in SYSTEM_PROMPT


async def _gemini_backend(clip: bytes | None):
    user = FakeLeg()
    bridge = Bridge("g1", FakeLeg(), user)

    async def on_cue(cue: str, confidence: float) -> str:
        return "none"

    backend = GeminiLiveBackend("g1", bridge, on_cue, whisper_pcm=clip)
    sent: list[str] = []

    async def capture(text: str) -> None:
        sent.append(text)

    backend.send_caller_text = capture  # type: ignore[method-assign]
    return backend, bridge, user, sent


async def test_gemini_plays_the_recorded_warning_at_once_then_asks_for_a_short_follow_up():
    clip = b"D" * 2400
    backend, bridge, user, sent = await _gemini_backend(clip)
    bridge.start_intervention()
    await backend.send_intervene("hi")
    assert user.writes == [(WHISPER, clip)] and sent == ["FOLLOW_UP hi"]
    bridge.model_turn_complete()  # a stale end-of-turn from an earlier model turn arrives
    assert bridge.gate.is_open, "so the model's follow-up is still allowed through"


async def test_gemini_speaks_the_whole_warning_when_no_recording_exists():
    backend, bridge, user, sent = await _gemini_backend(None)
    bridge.start_intervention()
    await backend.send_intervene("en")
    assert user.writes == [] and sent == ["INTERVENE en"]


async def test_the_recorded_warning_never_plays_without_an_intervention():
    backend, bridge, user, _ = await _gemini_backend(b"D" * 2400)
    await backend.send_intervene("en")  # gate closed
    assert user.writes == []


def test_run_config_whisper_mode_and_long_call_support():
    cfg = build_run_config()
    assert cfg.response_modalities == ["AUDIO"]
    assert cfg.proactivity is not None and cfg.proactivity.proactive_audio is True
    assert cfg.enable_affective_dialog is True
    assert cfg.session_resumption is not None
    assert cfg.context_window_compression is not None


async def test_log_cue_tool_schema_is_enum_constrained():
    backend = GeminiLiveBackend("s1", Bridge("s1", FakeLeg(), FakeLeg()), on_cue=_never_called)
    agent = backend._build_agent()
    [tool] = agent.tools
    declaration = tool._get_declaration()
    assert declaration.name == "log_cue"
    properties = declaration.parameters_json_schema["properties"]
    assert set(properties["cue_type"]["enum"]) == set(CUE_TYPES)
    assert properties["confidence"]["type"] == "number"


async def test_cue_reports_do_not_start_a_model_turn():
    backend = GeminiLiveBackend("s1", Bridge("s1", FakeLeg(), FakeLeg()), on_cue=_never_called)
    [tool] = backend._build_agent().tools
    assert isinstance(tool, FunctionTool)
    assert tool.behavior == types.Behavior.NON_BLOCKING
    assert tool.response_scheduling == types.FunctionResponseScheduling.SILENT


def test_prompt_reports_each_cue_once_until_reset():
    assert "at most once per call" in SYSTEM_PROMPT and '"RESET"' in SYSTEM_PROMPT


async def test_gemini_is_told_when_the_user_clears_the_alert():
    backend, _, _, sent = await _gemini_backend(None)
    await backend.send_reset()
    assert sent == ["RESET"]


async def test_user_stop_resets_the_guardian():
    call = await make_call(scenario("scam_digital_arrest_cbi"))
    resets: list[bool] = []

    async def reset() -> None:
        resets.append(True)

    call.tools.reset_guardian = reset
    await call.tools.user_stop()
    assert resets == [True]


async def _never_called(cue_type: str, confidence: float) -> str:
    raise AssertionError("not expected")


async def test_scripted_backend_reports_cues_per_caller_turn():
    scn = scenario("scam_customs_parcel")
    call = await make_call(scn)
    caller_turns = [t for t in scn["turns"] if t["speaker"] == "caller"]
    for i, turn in enumerate(caller_turns):
        await call.backend.end_caller_turn()
        logged = [c.cue_type for c in call.tools.engine.cues]
        expected = [c for t in caller_turns[: i + 1] for c, _ in t["cues"]]
        assert logged == expected, turn["text"]


async def test_scripted_whisper_goes_through_the_gate():
    call = await make_call(scenario("scam_digital_arrest_cbi"))
    await call.backend.send_intervene("en")  # no intervention started: gate closed
    assert call.user_leg.bytes_of(WHISPER) == 0 and call.bridge.gate.dropped_chunks > 0


def test_create_backend_selects_by_name():
    bridge = Bridge("s1", FakeLeg(), FakeLeg())
    assert isinstance(create_backend("scripted", session_id="s1", bridge=bridge, on_cue=_never_called,
                                     scenario=scenario("scam_customs_parcel")), ScriptedBackend)
    assert isinstance(create_backend("gemini", session_id="s1", bridge=bridge, on_cue=_never_called),
                      GeminiLiveBackend)
    with pytest.raises(ValueError):
        create_backend("nope", session_id="s1", bridge=bridge, on_cue=_never_called)
    with pytest.raises(ValueError):
        create_backend("scripted", session_id="s1", bridge=bridge, on_cue=_never_called)


# ---- cloud: real Gemini Live ----

async def _settle(call, quiet: float = 5.0, limit: float = 45.0) -> None:
    """Wait until no new cue has arrived for `quiet` seconds (Gemini reports cues one by one, some late)."""
    waited, seen, quiet_for = 0.0, -1, 0.0
    while waited < limit:
        await asyncio.sleep(1)
        waited += 1
        if len(call.tools.engine.cues) != seen:
            seen, quiet_for = len(call.tools.engine.cues), 0.0
        else:
            quiet_for += 1
            if quiet_for >= quiet:
                return


async def _gemini_call(text: str):
    call = await make_call(scenario("genuine_courier_otp"), session_id="live-smoke")
    backend = GeminiLiveBackend("live-smoke", call.bridge, call.tools.log_cue)
    call.bridge.guardian = backend
    call.tools.intervene = backend.send_intervene
    await backend.start()
    await backend.send_caller_text(text)
    finished = await backend.wait_turn_complete(timeout=40)
    await _settle(call)
    await backend.close()
    return call, backend, finished


@pytest.mark.cloud
async def test_gemini_logs_cues_from_scam_line():
    call, backend, _ = await _gemini_call(SCAM_LINE)
    assert backend.failed is None, backend.failed
    logged = {c.cue_type for c in call.tools.engine.cues}
    print("cues:", sorted(logged), "score:", call.tools.engine.score)
    # The engine escalates at the third category, and the intervention can pre-empt the last two reports.
    assert len(logged) >= 3, f"expected at least three cue categories, got {sorted(logged)}"
    assert call.tools.intervened, "a scam line with this many cues must escalate"
    heard = call.user_leg.bytes_of(WHISPER) > 0
    assert heard == call.tools.intervened, "the user hears the model only if the engine escalated"
    assert call.caller_leg.bytes_of(WHISPER) == 0


@pytest.mark.cloud
async def test_gemini_silent_on_benign_line():
    call, backend, _ = await _gemini_call(BENIGN_LINE)
    assert backend.failed is None, backend.failed
    assert call.tools.engine.score < 40, sorted({c.cue_type for c in call.tools.engine.cues})
    assert call.user_leg.bytes_of(WHISPER) == 0 and not call.tools.intervened
    assert call.caller_leg.writes == []


@pytest.mark.cloud
async def test_gemini_whispers_only_after_intervene():
    call = await make_call(scenario("scam_digital_arrest_cbi"), session_id="live-whisper")
    backend = GeminiLiveBackend("live-whisper", call.bridge, call.tools.log_cue)
    call.bridge.guardian = backend
    call.tools.intervene = backend.send_intervene
    await backend.start()
    await backend.send_caller_text(SCAM_LINE)
    await backend.wait_turn_complete(timeout=40)
    await _settle(call)
    assert call.tools.intervened, "the engine should have escalated on this line"
    assert await backend.wait_turn_complete(timeout=40)
    await backend.close()
    assert backend.failed is None, backend.failed
    assert call.user_leg.bytes_of(WHISPER) > 0, "the intervention should have been spoken to the user"
    assert call.caller_leg.bytes_of(WHISPER) == 0
