"""Deterministic risk engine for ScamBreaker.

Phase 1: pure logic, no audio, no cloud. Gemini Live (or any cue detector)
calls add_cue(); this module decides whether to stay silent, show a warning,
or speak an intervention.
"""
import time
from dataclasses import dataclass, field

CUE_WEIGHTS = {
    "AUTHORITY_CLAIM": 25,
    "ARREST_THREAT": 30,
    "SECRECY_DEMAND": 35,
    "DONT_HANG_UP": 20,
    "MONEY_MOVEMENT": 30,
}
MEDIUM_THRESHOLD = 40   # silent on-screen warning
HIGH_THRESHOLD = 75     # spoken intervention, only with 2+ distinct categories
MIN_CONFIDENCE = 0.5    # cues below this are ignored
COOLDOWN_SECONDS = 180

NONE = "none"
WARN = "raise_warning"
SPEAK = "speak_intervention"


@dataclass
class Cue:
    cue_type: str
    confidence: float
    timestamp: float


@dataclass
class RiskEngine:
    session_id: str
    clock: object = time.monotonic
    cues: list = field(default_factory=list)
    cooldown_until: float = 0.0

    def categories(self) -> set:
        return {c.cue_type for c in self.cues}

    @property
    def score(self) -> int:
        # Each category counts once, however many times it is heard.
        return min(100, sum(CUE_WEIGHTS[c] for c in self.categories()))

    def in_cooldown(self) -> bool:
        return self.clock() < self.cooldown_until

    def add_cue(self, cue_type: str, confidence: float) -> str:
        if cue_type not in CUE_WEIGHTS:
            raise ValueError(f"unknown cue type: {cue_type}")
        if confidence < MIN_CONFIDENCE:
            return NONE
        self.cues.append(Cue(cue_type, confidence, self.clock()))
        return self.decide()

    def decide(self) -> str:
        if self.in_cooldown():
            return NONE
        if self.score >= HIGH_THRESHOLD and len(self.categories()) >= 2:
            return SPEAK
        if self.score >= MEDIUM_THRESHOLD:
            return WARN
        return NONE

    def reset(self) -> int:
        """User said 'stop' or tapped 'Not a Scam'. Clears cues, starts cooldown."""
        self.cues.clear()
        self.cooldown_until = self.clock() + COOLDOWN_SECONDS
        return self.score
