"""One summary line per call, for the Cloud Monitoring dashboard: numbers and ids only."""
import logging
import re

from conftest import make_call, play_turn, scenario

from server import metrics

SUMMARY = re.compile(
    r"call_summary session=\S+ outcome=(\w+) max_score=(\d+) seconds=(\d+) first_cue_ms=(\S+) speak_ms=(\S+)"
)


def summary_line(caplog) -> str:
    [line] = [r.getMessage() for r in caplog.records if r.getMessage().startswith("call_summary")]
    return line


async def test_each_call_ends_with_one_numbers_only_summary_line(caplog):
    caplog.set_level(logging.INFO)
    scn = scenario("scam_relative_otp_hi")
    call = await make_call(scn)
    for turn in scn["turns"]:
        await play_turn(call, turn)
    await call.tools.hangup()
    match = SUMMARY.fullmatch(summary_line(caplog))
    assert match, "the dashboard parses this exact format"
    outcome, max_score, seconds, _, _ = match.groups()
    assert outcome == "intervened" and int(max_score) >= 75 and int(seconds) >= 0


async def test_a_call_that_never_spoke_logs_dashes_for_latency(caplog):
    caplog.set_level(logging.INFO)
    call = await make_call(scenario("genuine_courier_otp"))
    await call.tools.hangup()
    assert summary_line(caplog).endswith("first_cue_ms=- speak_ms=-")


def test_call_length_counts_from_the_first_audio(monkeypatch):
    monkeypatch.setattr(metrics, "now", lambda: 75.0)
    metrics.clear("length")
    assert metrics.call_seconds("length") == 0, "no audio yet"
    metrics.mark_at("length", "audio_in", 10.0)
    assert metrics.call_seconds("length") == 65
    metrics.clear("length")
