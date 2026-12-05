"""Runs the labelled mock calls through the real pipeline and reports how well ScamBreaker did.

Usage:
  python scripts/run_live_eval.py                         # all 20 scenarios, Gemini Live (needs cloud)
  python scripts/run_live_eval.py --backend scripted      # offline sanity check of the scoring
  python scripts/run_live_eval.py --scenario scam_digital_arrest_cbi --out eval.json

Reports, per scenario and in total:
  detection rate        scam calls that got a warning or the spoken intervention
  intervention rate     scam calls that got the spoken intervention
  warning false alarms  genuine calls that got the on-screen warning only
  spoken false alarms   genuine calls where the guardian spoke to the user
  scam cue recall       labelled cue categories the model reported on scam calls; extra ones are listed too
  genuine noise         cue categories reported at or above the minimum confidence on genuine calls, whose
                        labels are all below it (the prompt asks for a low confidence on normal calls)
  cue lag               end of the labelled sentence to the model's report of that cue
  speak lag             end of the sentence that makes the labels call for speech, to the intervention
  round trips           log_cue tool calls, repeats of an already reported category, and model audio
                        the gate dropped (speech nobody asked for: wasted output and a sign of extra turns)
  cost                  model tokens, caller audio minutes, and a price if EVAL_USD_PER_AUDIO_MINUTE is set

Zero storage: the output has scenario ids, cue types and numbers only. No transcript, audio or model text is kept.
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
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server import logging_filter, metrics  # noqa: E402
from server.bridge import is_voiced  # noqa: E402
from server.config import settings  # noqa: E402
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
from server.risk_engine import SPEAK, RiskEngine  # noqa: E402
from server.scenarios import SCENARIOS  # noqa: E402

BYTES_PER_SECOND = 16_000 * 2  # 16 kHz, 16-bit mono caller audio
EVAL_USER = "eval"


@dataclass
class CallResult:
    scenario_id: str
    label: str
    input: str  # "audio" (fixtures, realistic timing) or "text" (injected lines)
    warned: bool
    intervened: bool
    max_score: int
    failed: str | None  # the model stream died (exception class): its misses are not detection misses
    expected: list[str]  # cue categories the labels mark at or above the minimum confidence
    missed: list[str]  # expected but never reported at or above the minimum confidence
    extra: list[str]  # reported at or above the minimum confidence but not in the labels
    tool_calls: int  # every log_cue call, low confidence and repeats included
    repeat_calls: int  # calls for a category that had already been reported
    dropped_model_audio: int  # model audio chunks the gate threw away
    audio_seconds: float
    first_cue_ms: int | None  # caller's first voice to the first cue
    speak_ms: int | None  # caller's first voice to the decision to speak
    cue_lag_ms: list[int] = field(default_factory=list)
    speak_lag_ms: int | None = None
    prompt_tokens: int = 0
    response_tokens: int = 0
    thinking_tokens: int = 0


class CallTap:
    """Timestamps for one eval call: turn indexes, cue types and times. Never text or audio."""

    def __init__(self) -> None:
        self.turn = -1
        self.speech_end: dict[int, float] = {}  # caller turn index -> time of its last voiced chunk
        self.cues: list[tuple[str, float, float]] = []  # (cue type, confidence, time)
        self.intervened_at: float | None = None

    def attach(self, call: ActiveCall) -> None:
        call.channel.listeners.append(self._on_event)
        hear = call.bridge.caller_audio
        report = call.guardian._on_cue  # type: ignore[attr-defined]

        async def caller_audio(pcm: bytes) -> None:
            if is_voiced(pcm):
                self.speech_end[self.turn] = time.monotonic()
            await hear(pcm)

        async def on_cue(cue_type: str, confidence: float) -> str:
            self.cues.append((cue_type, confidence, time.monotonic()))
            return await report(cue_type, confidence)

        call.bridge.caller_audio = caller_audio  # type: ignore[method-assign]
        call.guardian._on_cue = on_cue  # type: ignore[attr-defined]

    async def _on_event(self, event: dict[str, Any]) -> None:
        if event["type"] == "script_line":
            self.turn = event["n"] - 1
        elif event["type"] == "intervention" and self.intervened_at is None:
            self.intervened_at = time.monotonic()


def labelled_cues(scenario: dict[str, Any]) -> list[tuple[int, str]]:
    """(turn index, category) for every labelled cue the engine would accept."""
    return [
        (index, cue)
        for index, turn in enumerate(scenario["turns"])
        for cue, confidence in turn["cues"]
        if confidence >= settings.min_confidence
    ]


def label_speak_turn(scenario: dict[str, Any]) -> int | None:
    """The turn whose labelled cues make the rules call for speech, if any."""
    engine = RiskEngine("labels", clock=lambda: 0.0)
    for index, turn in enumerate(scenario["turns"]):
        if any(engine.add_cue(cue, confidence) == SPEAK for cue, confidence in turn["cues"]):
            return index
    return None


def caller_audio_seconds(scenario: dict[str, Any], fixtures_dir: Path) -> float:
    total = 0
    for index, turn in enumerate(scenario["turns"]):
        if turn["speaker"] != "caller":
            continue
        path = fixtures_dir / scenario["id"] / f"{index:02d}_{turn['speaker']}.pcm"
        total += path.stat().st_size if path.is_file() else 0
    return total / BYTES_PER_SECOND


def ms(start: float | None, end: float | None) -> int | None:
    return None if start is None or end is None else round((end - start) * 1000)


async def run_one(scenario: dict[str, Any], backend: str, pace: float, fixtures_dir: Path) -> CallResult:
    session_id = uuid.uuid4().hex
    call = await start_call(session_id, scenario, backend, EVAL_USER, InMemoryRepository(), UiChannel(), fixtures_dir)
    tap = CallTap()
    tap.attach(call)
    try:
        # show_script only tells the tap which turn is playing; the lines stay in this process's memory.
        await run_scenario(call, pace=pace, show_script=True, realtime=True)
        timing = metrics.latency(session_id)  # read before finish_call clears the marks
    finally:
        await finish_call(call)

    labels = labelled_cues(scenario)
    expected = sorted({cue for _, cue in labels})
    accepted = [(cue, at) for cue, confidence, at in tap.cues if confidence >= settings.min_confidence]
    first_report: dict[str, float] = {}
    for cue, at in accepted:
        first_report.setdefault(cue, at)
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
        input="audio" if has_audio(fixtures_dir, scenario) else "text",
        warned=call.tools.warned,
        intervened=call.tools.intervened,
        max_score=call.tools.max_score,
        failed=getattr(call.guardian, "failed", None),
        expected=expected,
        missed=[cue for cue in expected if cue not in first_report],
        extra=sorted(set(first_report) - set(expected)),
        tool_calls=len(tap.cues),
        repeat_calls=len(tap.cues) - len({cue for cue, _, _ in tap.cues}),
        dropped_model_audio=call.bridge.gate.dropped_chunks,
        audio_seconds=round(caller_audio_seconds(scenario, fixtures_dir), 1),
        first_cue_ms=timing.get("first_cue_ms"),
        speak_ms=timing.get("speak_ms"),
        cue_lag_ms=cue_lag,
        speak_lag_ms=ms(tap.speech_end.get(speak_turn) if speak_turn is not None else None, tap.intervened_at),
        prompt_tokens=sum(u[0] for u in usage),
        response_tokens=sum(u[1] for u in usage),
        thinking_tokens=sum(u[2] for u in usage),
    )


def median(values: list[int]) -> int | None:
    return round(statistics.median(values)) if values else None


def summarise(results: list[CallResult]) -> dict[str, Any]:
    scams = [r for r in results if r.label == "scam"]
    genuine = [r for r in results if r.label == "genuine"]

    def rate(hits: int, total: int) -> float | None:
        return round(hits / total, 3) if total else None

    expected = sum(len(r.expected) for r in scams)
    audio_minutes = sum(r.audio_seconds for r in results) / 60
    price = os.getenv("EVAL_USD_PER_AUDIO_MINUTE")
    return {
        "calls": len(results),
        "failed_streams": sum(r.failed is not None for r in results),
        "scam_calls": len(scams),
        "genuine_calls": len(genuine),
        "detection_rate": rate(sum(r.warned or r.intervened for r in scams), len(scams)),
        "intervention_rate": rate(sum(r.intervened for r in scams), len(scams)),
        "warning_false_alarm_rate": rate(sum(r.warned and not r.intervened for r in genuine), len(genuine)),
        "spoken_false_alarm_rate": rate(sum(r.intervened for r in genuine), len(genuine)),
        "scam_cue_recall": rate(expected - sum(len(r.missed) for r in scams), expected),
        "scam_extra_categories": sum(len(r.extra) for r in scams),
        "genuine_noise_categories": sum(len(r.extra) for r in genuine),
        "median_cue_lag_ms": median([lag for r in results for lag in r.cue_lag_ms]),
        "median_speak_lag_ms": median([r.speak_lag_ms for r in scams if r.speak_lag_ms is not None]),
        "median_first_cue_ms": median([r.first_cue_ms for r in scams if r.first_cue_ms is not None]),
        "median_time_to_intervention_ms": median([r.speak_ms for r in scams if r.speak_ms is not None]),
        "tool_calls": sum(r.tool_calls for r in results),
        "repeat_tool_calls": sum(r.repeat_calls for r in results),
        "dropped_model_audio_chunks": sum(r.dropped_model_audio for r in results),
        "prompt_tokens": sum(r.prompt_tokens for r in results),
        "response_tokens": sum(r.response_tokens for r in results),
        "thinking_tokens": sum(r.thinking_tokens for r in results),
        "caller_audio_minutes": round(audio_minutes, 2),
        "estimated_cost_usd": (
            round(audio_minutes * float(price), 4) if price else "not priced: set EVAL_USD_PER_AUDIO_MINUTE"
        ),
    }


def print_report(results: list[CallResult], summary: dict[str, Any]) -> None:
    head = [("scenario", 32), ("warn", 6), ("speak", 6), ("score", 6), ("calls", 6), ("rep", 4), ("drop", 6)]
    print("".join(f"{name:<{width}}" for name, width in head) + f"{'cue lag':>9}{'speak lag':>10}  missed / extra")
    for r in results:
        cues = ", ".join([f"-{c}" for c in r.missed] + [f"+{c}" for c in r.extra])
        if r.failed:
            cues = f"STREAM FAILED ({r.failed}) {cues}"
        print(
            f"{r.scenario_id:<32}{'yes' if r.warned else '-':<6}{'yes' if r.intervened else '-':<6}{r.max_score:<6}"
            f"{r.tool_calls:<6}{r.repeat_calls:<4}{r.dropped_model_audio:<6}"
            f"{_ms(median(r.cue_lag_ms)):>9}{_ms(r.speak_lag_ms):>10}  {cues}"
        )
    print()
    for key, value in summary.items():
        print(f"{key:<32}{value}")


def _ms(value: int | None) -> str:
    return "-" if value is None else f"{value} ms"


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--backend", choices=["gemini", "scripted"], default="gemini")
    parser.add_argument("--scenario", action="append", help="scenario id (repeat for several); default all")
    parser.add_argument("--pace", type=float, default=0.5, help="seconds before each turn (default 0.5)")
    parser.add_argument("--out", type=Path, help="also write the numbers to this JSON file")
    args = parser.parse_args()

    logging_filter.install()
    chosen = [s for s in SCENARIOS if not args.scenario or s["id"] in args.scenario]
    if not chosen:
        parser.error("no scenario matches --scenario")

    results = []
    for scenario in chosen:
        print(f"running {scenario['id']} ...", flush=True)
        results.append(await run_one(scenario, args.backend, args.pace, FIXTURES_DIR))

    summary = summarise(results)
    print_report(results, summary)
    if args.out:
        payload = {"backend": args.backend, "summary": summary, "calls": [asdict(r) for r in results]}
        args.out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"\nwrote {args.out}")


if __name__ == "__main__":
    asyncio.run(main())
