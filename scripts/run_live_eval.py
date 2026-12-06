"""Runs the labelled mock calls through the real pipeline and reports how well ScamBreaker did.

Usage:
  python scripts/run_live_eval.py                         # every scenario, Gemini Live (needs cloud)
  python scripts/run_live_eval.py --backend scripted      # offline sanity check of the scoring
  python scripts/run_live_eval.py --scenario scam_digital_arrest_cbi --out eval.json
  python scripts/run_live_eval.py --runs 3                # every call three times: spread across runs
  python scripts/run_live_eval.py --noise babble --snr 10 --phone-line --loss 0.02   # a noisy, narrowband line

Reports, per scenario and in total:
  detection rate        scam calls that got any response: a warning, a check or the spoken intervention
  caught as expected    each scam got its labelled response: the spoken intervention, or for "someone you know,
                        new number" calls without escalation, the check (the intervention also counts there)
  intervention rate     scam calls labelled for the spoken intervention that got it
  check rate            "someone you know" scams labelled for a check that got one (or the intervention)
  over-escalated        "someone you know" scams labelled for a check that got the full hold and warning
  warning false alarms  genuine calls that got the on-screen warning only
  check false alarms    genuine calls that got the "check who is calling" card; nudge: and the spoken line
  spoken false alarms   genuine calls where the guardian put the caller on hold and spoke to the user
  scam type accuracy    scam calls whose assessed kind of scam matches the label
  final verdict         the model's last verdict on each call (NORMAL, UNCLEAR, LIKELY_SCAM, SCAM)
  scam evidence recall  labelled tactics the model gave as evidence on scam calls; extra ones are listed too
  genuine noise         tactics kept as evidence on genuine calls (only kept when the verdict is not NORMAL)
  cue lag               end of the labelled sentence to the first assessment that gives that tactic as evidence
  speak lag             end of the sentence after which the labels call for speech, to the intervention
  hops (p50 / p95)      for the assessment that made the rules speak: sentence end -> Gemini's assessment ->
                        decision -> warning handed to the user's leg; and the cue-log save, which is done after
                        the warning. Network and device hops need a real phone: see the call summary in the app.
  round trips           assess_call tool calls, and model audio the gate dropped (speech nobody asked for:
                        wasted output and a sign of extra turns)
  cost                  model tokens, audio minutes the guardian heard (both sides), and a price if
                        EVAL_USD_PER_AUDIO_MINUTE is set

Line conditions (scripts/call_conditions.py) are applied to the caller's audio in memory as it streams, so the
guardian and the user hear the noisy line; timing labels use the clean audio, so lags stay comparable.

Zero storage: the output has scenario ids, enum values and numbers only. No transcript, audio or model text is kept.
Audio fixtures (tests/fixtures) give realistic timing; a scenario without them runs as text and is labelled so.
"""

import argparse
import asyncio
import json
import os
import statistics
import sys
import time
import uuid
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.call_conditions import NOISES, Conditions, LineSimulator, babble_voices, speech_rms  # noqa: E402
from server import logging_filter, metrics  # noqa: E402
from server.bridge import is_voiced  # noqa: E402
from server.config import settings  # noqa: E402
from server.guardian_agent import scripted_assessment  # noqa: E402
from server.metrics import HOPS  # noqa: E402
from server.mock_call_streamer import (  # noqa: E402
    FIXTURES_DIR,
    ActiveCall,
    UiChannel,
    finish_call,
    has_audio,
    run_scenario,
    start_call,
)
from server.repository import InMemoryRepository  # noqa: E402
from server.risk_engine import SPEAK, Assessment, RiskEngine  # noqa: E402
from server.scenarios import SCENARIOS  # noqa: E402

BYTES_PER_SECOND = 16_000 * 2  # 16 kHz, 16-bit mono caller audio
EVAL_USER = "eval"
CLEAN = Conditions()


@dataclass
class CallResult:
    scenario_id: str
    label: str
    conditions: str  # the line: clean, or noise, phone line and packet loss
    input: str  # "audio" (fixtures, realistic timing) or "text" (injected lines)
    expect: str  # the labelled response: speak, check or silent
    warned: bool
    checked: bool
    nudged: bool
    intervened: bool
    max_score: int
    final_verdict: str | None  # the model's last verdict on the call
    assessed_scenario: str | None  # the last specific kind of scam assessed, if any
    scenario_label: str
    failed: str | None  # the model stream died (exception class): its misses are not detection misses
    expected: list[str]  # tactics the labels mark at or above the minimum confidence
    missed: list[str]  # expected but never kept as evidence
    extra: list[str]  # kept as evidence but not in the labels
    tool_calls: int  # every assess_call, low confidence included
    dropped_model_audio: int  # model audio chunks the gate threw away
    audio_seconds: float
    first_cue_ms: int | None  # caller's first voice to the first cue
    speak_ms: int | None  # caller's first voice to the decision to speak
    cue_lag_ms: list[int] = field(default_factory=list)
    speak_lag_ms: int | None = None
    hops_ms: dict[str, int] = field(default_factory=dict)  # server-side hops behind the decision to speak
    run: int = 1
    prompt_tokens: int = 0
    response_tokens: int = 0
    thinking_tokens: int = 0


class CallTap:
    """Timestamps for one eval call: turn indexes, assessments and times. Never text or audio."""

    def __init__(self) -> None:
        self.turn = -1
        self.speech_end: dict[int, float] = {}  # caller turn index -> time of its last voiced chunk
        self.assessments: list[tuple[Assessment, float]] = []  # (assessment, time)
        self.intervened_at: float | None = None
        self.nudged = False

    def attach(self, call: ActiveCall, line: LineSimulator | None = None) -> None:
        call.channel.listeners.append(self._on_event)
        hear = call.bridge.caller_audio
        report = call.guardian._on_assess  # type: ignore[attr-defined]

        async def caller_audio(pcm: bytes) -> None:
            if is_voiced(pcm):  # the clean audio: when the caller really stopped speaking
                self.speech_end[self.turn] = time.perf_counter()
            await hear(line.apply(pcm) if line else pcm)

        async def on_assess(assessment: Assessment) -> str:
            self.assessments.append((assessment, time.perf_counter()))
            return await report(assessment)

        call.bridge.caller_audio = caller_audio  # type: ignore[method-assign]
        call.guardian._on_assess = on_assess  # type: ignore[attr-defined]

    async def _on_event(self, event: dict[str, Any]) -> None:
        if event["type"] == "script_line":
            self.turn = event["n"] - 1
        elif event["type"] == "intervention" and self.intervened_at is None:
            self.intervened_at = time.perf_counter()
        elif event["type"] == "check_first":
            self.nudged = self.nudged or event["nudge"]


def labelled_cues(scenario: dict[str, Any]) -> list[tuple[int, str]]:
    """(turn index, tactic) for every labelled cue at or above the minimum confidence."""
    return [
        (index, cue)
        for index, turn in enumerate(scenario["turns"])
        for cue, confidence in turn["cues"]
        if confidence >= settings.min_confidence
    ]


def label_speak_turn(scenario: dict[str, Any]) -> int | None:
    """The caller turn after which an assessment made from the labels calls for speech, if any."""
    engine, heard = RiskEngine("labels", clock=lambda: 0.0), []
    for index, turn in enumerate(scenario["turns"]):
        if turn["speaker"] != "caller":
            continue
        heard += [c for c, conf in turn["cues"] if conf >= engine.min_confidence and c not in heard]
        if engine.assess(scripted_assessment(heard, scenario["scenario"]))[0] == SPEAK:
            return index
    return None


def expected_response(scenario: dict[str, Any]) -> str:
    return scenario.get("expect", "speak" if scenario["label"] == "scam" else "silent")


def heard_audio_seconds(scenario: dict[str, Any], fixtures_dir: Path) -> float:
    """Audio the guardian hears: both sides (HEAR_USER) or the caller's only."""
    total = 0
    for index, turn in enumerate(scenario["turns"]):
        if turn["speaker"] != "caller" and not settings.hear_user:
            continue
        path = fixtures_dir / scenario["id"] / f"{index:02d}_{turn['speaker']}.pcm"
        total += path.stat().st_size if path.is_file() else 0
    return total / BYTES_PER_SECOND


def ms(start: float | None, end: float | None) -> int | None:
    return None if start is None or end is None else round((end - start) * 1000)


def line_for(scenario: dict[str, Any], conditions: Conditions, fixtures_dir: Path) -> LineSimulator | None:
    """The simulated line for this call, seeded by its id so every run of it hears the same noise."""
    if conditions.clean:
        return None
    caller = b"".join(p.read_bytes() for p in sorted((fixtures_dir / scenario["id"]).glob("*_caller.pcm")))
    babble = babble_voices(fixtures_dir, exclude=scenario["id"]) if conditions.noise == "babble" else b""
    return LineSimulator(conditions, speech_rms(caller), zlib.crc32(scenario["id"].encode()), babble)


async def run_one(
    scenario: dict[str, Any], backend: str, pace: float, fixtures_dir: Path, conditions: Conditions = CLEAN
) -> CallResult:
    session_id = uuid.uuid4().hex
    call = await start_call(session_id, scenario, backend, EVAL_USER, InMemoryRepository(), UiChannel(), fixtures_dir)
    tap = CallTap()
    tap.attach(call, line_for(scenario, conditions, fixtures_dir))
    try:
        # show_script only tells the tap which turn is playing; the lines stay in this process's memory.
        await run_scenario(call, pace=pace, show_script=True, realtime=True)
        timing = metrics.latency(session_id)  # read before finish_call clears the marks
    finally:
        await finish_call(call)

    labels = labelled_cues(scenario)
    expected = sorted({cue for _, cue in labels})
    # Evidence the engine kept: from assessments it acted on, with a verdict other than NORMAL.
    first_report: dict[str, float] = {}
    for assessment, at in tap.assessments:
        if assessment.confidence >= settings.min_confidence and assessment.verdict != "NORMAL":
            for cue in assessment.evidence:
                first_report.setdefault(cue, at)
    acted = [a for a, _ in tap.assessments if a.confidence >= settings.min_confidence]
    first_label: dict[str, int] = {}
    for index, cue in labels:
        first_label.setdefault(cue, index)
    cue_lag = [
        lag
        for cue, index in first_label.items()
        if (lag := ms(tap.speech_end.get(index), first_report.get(cue))) is not None
    ]
    speak_turn = label_speak_turn(scenario)
    usage = getattr(call.guardian, "usage", [])
    return CallResult(
        scenario_id=scenario["id"],
        label=scenario["label"],
        conditions=conditions.label(),
        input="audio" if has_audio(fixtures_dir, scenario) else "text",
        expect=expected_response(scenario),
        warned=call.tools.warned,
        checked=call.tools.checked,
        nudged=tap.nudged,
        intervened=call.tools.intervened,
        max_score=call.tools.max_score,
        final_verdict=acted[-1].verdict if acted else None,
        assessed_scenario=call.tools.scenario,
        scenario_label=scenario["scenario"],
        failed=getattr(call.guardian, "failed", None),
        expected=expected,
        missed=[cue for cue in expected if cue not in first_report],
        extra=sorted(set(first_report) - set(expected)),
        tool_calls=len(tap.assessments),
        dropped_model_audio=call.bridge.gate.dropped_chunks,
        audio_seconds=round(heard_audio_seconds(scenario, fixtures_dir), 1),
        hops_ms={k: v for k, v in timing.items() if k in SERVER_HOPS},
        first_cue_ms=timing.get("first_cue_ms"),
        speak_ms=timing.get("speak_ms"),
        cue_lag_ms=cue_lag,
        speak_lag_ms=ms(tap.speech_end.get(speak_turn) if speak_turn is not None else None, tap.intervened_at),
        prompt_tokens=sum(u[0] for u in usage),
        response_tokens=sum(u[1] for u in usage),
        thinking_tokens=sum(u[2] for u in usage),
    )


SERVER_HOPS = tuple(h for h in HOPS if h not in ("network_ms", "device_ms")) + ("cue_log_save_ms",)


def percentile(values: list[int], q: float) -> int | None:
    """Nearest-rank percentile."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, min(len(ordered) - 1, round(q * len(ordered) + 0.5) - 1))]


def median(values: list[int]) -> int | None:
    return round(statistics.median(values)) if values else None


def verdict_counts(results: list[CallResult]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for r in results:
        key = r.final_verdict or "no_assessment"
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))


def summarise(results: list[CallResult]) -> dict[str, Any]:
    scams = [r for r in results if r.label == "scam"]
    genuine = [r for r in results if r.label == "genuine"]
    to_speak = [r for r in scams if r.expect == "speak"]
    to_check = [r for r in scams if r.expect == "check"]

    def caught(r: CallResult) -> bool:
        return r.intervened if r.expect == "speak" else r.checked or r.intervened

    def rate(hits: int, total: int) -> float | None:
        return round(hits / total, 3) if total else None

    expected = sum(len(r.expected) for r in scams)
    audio_minutes = sum(r.audio_seconds for r in results) / 60
    price = os.getenv("EVAL_USD_PER_AUDIO_MINUTE")
    return {
        "conditions": sorted({r.conditions for r in results}),
        "calls": len(results),
        "failed_streams": sum(r.failed is not None for r in results),
        "scam_calls": len(scams),
        "genuine_calls": len(genuine),
        "detection_rate": rate(sum(r.warned or r.checked or r.intervened for r in scams), len(scams)),
        "caught_as_expected_rate": rate(sum(caught(r) for r in scams), len(scams)),
        "intervention_rate": rate(sum(r.intervened for r in to_speak), len(to_speak)),
        "check_rate": rate(sum(r.checked or r.intervened for r in to_check), len(to_check)),
        "over_escalated_checks": sum(r.intervened for r in to_check),
        "warning_false_alarm_rate": rate(sum(r.warned and not r.intervened for r in genuine), len(genuine)),
        "check_false_alarm_rate": rate(sum(r.checked for r in genuine), len(genuine)),
        "nudge_false_alarm_rate": rate(sum(r.nudged for r in genuine), len(genuine)),
        "spoken_false_alarm_rate": rate(sum(r.intervened for r in genuine), len(genuine)),
        "scam_type_accuracy": rate(sum(r.assessed_scenario == r.scenario_label for r in scams), len(scams)),
        "final_verdicts_scam": verdict_counts(scams),
        "final_verdicts_genuine": verdict_counts(genuine),
        "scam_evidence_recall": rate(expected - sum(len(r.missed) for r in scams), expected),
        "scam_extra_categories": sum(len(r.extra) for r in scams),
        "genuine_noise_categories": sum(len(r.extra) for r in genuine),
        "median_cue_lag_ms": median([lag for r in results for lag in r.cue_lag_ms]),
        "median_speak_lag_ms": median([r.speak_lag_ms for r in scams if r.speak_lag_ms is not None]),
        "median_first_cue_ms": median([r.first_cue_ms for r in scams if r.first_cue_ms is not None]),
        "median_time_to_intervention_ms": median([r.speak_ms for r in scams if r.speak_ms is not None]),
        **{
            f"{hop[:-3]}_p50_p95_ms": (percentile(vals, 0.5), percentile(vals, 0.95))
            for hop in SERVER_HOPS
            if (vals := [r.hops_ms[hop] for r in scams if hop in r.hops_ms])
        },
        "caught_as_expected_by_run": {
            run: rate(sum(caught(r) for r in scams if r.run == run), sum(r.run == run for r in scams))
            for run in sorted({r.run for r in results})
        },
        "spoken_false_alarms_by_run": {
            run: sum(r.intervened for r in genuine if r.run == run) for run in sorted({r.run for r in results})
        },
        "tool_calls": sum(r.tool_calls for r in results),
        "dropped_model_audio_chunks": sum(r.dropped_model_audio for r in results),
        "prompt_tokens": sum(r.prompt_tokens for r in results),
        "response_tokens": sum(r.response_tokens for r in results),
        "thinking_tokens": sum(r.thinking_tokens for r in results),
        "heard_audio_minutes": round(audio_minutes, 2),
        "estimated_cost_usd": (
            round(audio_minutes * float(price), 4) if price else "not priced: set EVAL_USD_PER_AUDIO_MINUTE"
        ),
    }


def print_report(results: list[CallResult], summary: dict[str, Any]) -> None:
    head = [("scenario", 40), ("warn", 6), ("check", 7), ("speak", 6), ("score", 6), ("verdict", 12),
            ("scam type", 22), ("calls", 6), ("drop", 6)]
    print("".join(f"{name:<{width}}" for name, width in head) + f"{'cue lag':>9}{'speak lag':>10}  missed / extra")
    multi = len({r.run for r in results}) > 1
    for r in results:
        name = f"{r.scenario_id}#{r.run}" if multi else r.scenario_id
        cues = ", ".join([f"-{c}" for c in r.missed] + [f"+{c}" for c in r.extra])
        kind = r.assessed_scenario or "-"
        if r.label == "scam" and r.assessed_scenario != r.scenario_label:
            kind += " (x)"
        if r.failed:
            cues = f"STREAM FAILED ({r.failed}) {cues}"
        check = ("nudge" if r.nudged else "card") if r.checked else "-"
        print(
            f"{name:<40}{'yes' if r.warned else '-':<6}{check:<7}{'yes' if r.intervened else '-':<6}{r.max_score:<6}"
            f"{r.final_verdict or '-':<12}{kind:<22}{r.tool_calls:<6}{r.dropped_model_audio:<6}"
            f"{_ms(median(r.cue_lag_ms)):>9}{_ms(r.speak_lag_ms):>10}  {cues}"
        )
    print()
    for key, value in summary.items():
        print(f"{key:<40}{value}")


def _ms(value: int | None) -> str:
    return "-" if value is None else f"{value} ms"


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--backend", choices=["gemini", "scripted"], default="gemini")
    parser.add_argument("--scenario", action="append", help="scenario id (repeat for several); default all")
    parser.add_argument("--pace", type=float, default=0.5, help="seconds before each turn (default 0.5)")
    parser.add_argument("--runs", type=int, default=1, help="run every call this many times (default 1)")
    parser.add_argument("--noise", choices=NOISES, default="none", help="background noise on the caller's line")
    parser.add_argument("--snr", type=float, default=10.0, help="speech-to-noise ratio in dB (default 10)")
    parser.add_argument("--phone-line", action="store_true", help="8 kHz mu-law phone band")
    parser.add_argument("--loss", type=float, default=0.0, help="share of 20 ms packets lost, e.g. 0.02")
    parser.add_argument("--out", type=Path, help="also write the numbers to this JSON file")
    args = parser.parse_args()

    logging_filter.install()
    conditions = Conditions(args.noise, args.snr, args.phone_line, args.loss)
    chosen = [s for s in SCENARIOS if not args.scenario or s["id"] in args.scenario]
    if not chosen:
        parser.error("no scenario matches --scenario")

    results = []
    for run in range(1, args.runs + 1):
        for scenario in chosen:
            print(f"run {run}: {scenario['id']} ...", flush=True)
            result = await run_one(scenario, args.backend, args.pace, FIXTURES_DIR, conditions)
            result.run = run
            results.append(result)

    summary = summarise(results)
    print_report(results, summary)
    if args.out:
        payload = {"backend": args.backend, "summary": summary, "calls": [asdict(r) for r in results]}
        args.out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"\nwrote {args.out}")


if __name__ == "__main__":
    asyncio.run(main())
