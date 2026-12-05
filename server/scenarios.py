"""The labelled mock-call scenarios (tests/scenarios.json), shared by the tests and the mock call streamer."""
import json
from pathlib import Path
from typing import Any

SCENARIOS: list[dict[str, Any]] = json.loads(
    (Path(__file__).resolve().parents[1] / "tests" / "scenarios.json").read_text(encoding="utf-8")
)


def scenario_summary(scenario: dict[str, Any]) -> dict[str, Any]:
    """What the app needs to show a scenario picker. Never the lines themselves."""
    return {k: scenario[k] for k in ("id", "label", "language", "note")} | {"turns": len(scenario["turns"])}
