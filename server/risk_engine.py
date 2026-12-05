"""Deterministic risk engine for ScamBreaker.

Pure logic, no audio, no cloud. Gemini Live (or any cue detector) calls add_cue();
this module decides whether to stay silent, show a warning, or speak an intervention.
Thresholds come from config so they can be tuned without code changes.
"""
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from server.config import settings

# Cues are scam tactics, not scam types, so a new scam built from old tactics is still caught.
# Pressure: how the caller pushes the user. Harm: what the caller asks the user to do.
PRESSURE_WEIGHTS = {
    "AUTHORITY_CLAIM": 25,
    "THREAT": 30,
    "SECRECY_DEMAND": 35,
    "DONT_HANG_UP": 20,
    "URGENCY": 15,
    "LURE": 25,
}
HARM_WEIGHTS = {
    "MONEY_MOVEMENT": 30,
    "CREDENTIAL_REQUEST": 30,
    "REMOTE_ACCESS": 30,
}
CUE_WEIGHTS = PRESSURE_WEIGHTS | HARM_WEIGHTS
CUE_TYPES = tuple(CUE_WEIGHTS)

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
    clock: Callable[[], float] = time.monotonic
    cues: list[Cue] = field(default_factory=list)
    cooldown_until: float = 0.0
    medium_threshold: int = settings.medium_threshold  # silent on-screen warning
    high_threshold: int = settings.high_threshold  # spoken intervention, only with 2+ distinct categories
    min_confidence: float = settings.min_confidence  # cues below this are ignored
    cooldown_seconds: float = settings.cooldown_seconds

    def categories(self) -> set[str]:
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
        if confidence < self.min_confidence:
            return NONE
        self.cues.append(Cue(cue_type, confidence, self.clock()))
        return self.decide()

    def decide(self) -> str:
        if self.in_cooldown():
            return NONE
        if self.score >= self.high_threshold and len(self.categories()) >= 2:
            return SPEAK
        if self.score >= self.medium_threshold:
            return WARN
        return NONE

    def reset(self) -> int:
        """User tapped 'Stop' or 'Not a Scam'. Clears cues, starts cooldown."""
        self.cues.clear()
        self.cooldown_until = self.clock() + self.cooldown_seconds
        return self.score
