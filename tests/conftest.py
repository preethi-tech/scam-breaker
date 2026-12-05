"""Shared helpers for the deterministic (no-cloud) test suite."""
import json
import pathlib

SCENARIOS: list[dict] = json.loads((pathlib.Path(__file__).parent / "scenarios.json").read_text(encoding="utf-8"))


class FakeClock:
    def __init__(self, t: float = 0.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def flatten_cues(scenario: dict) -> list[tuple[str, float]]:
    """All ground-truth cues of a dialogue, in turn order."""
    return [(c, conf) for turn in scenario["turns"] for c, conf in turn["cues"]]


def scenario(scenario_id: str) -> dict:
    return next(s for s in SCENARIOS if s["id"] == scenario_id)
