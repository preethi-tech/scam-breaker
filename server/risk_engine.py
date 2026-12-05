"""Deterministic decision policy for ScamBreaker.

Pure logic, no audio, no cloud. The guardian (Gemini Live, or the scripted stand-in) judges the whole conversation
after each caller turn and reports an Assessment: a verdict, the kind of scam, how far the scam script has got, and
the tactics heard so far as evidence. This module decides what to do with it: stay silent, show a warning, or speak.

The model's judgement is semantic; the decision to speak is not the model's alone. Speech needs a confident SCAM
verdict AND evidence that the call is harmful: a harmful request, or two forms of coercion. A wrong verdict without
that evidence can at most show a silent warning.
Thresholds come from config so they can be tuned without code changes.
"""
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from server.config import settings

# Tactics, reported as evidence. Pressure: how the caller pushes the user. Harm: what the caller asks the user to do.
PRESSURE_TACTICS = ("AUTHORITY_CLAIM", "THREAT", "SECRECY_DEMAND", "DONT_HANG_UP", "URGENCY", "LURE")
HARM_REQUESTS = ("MONEY_MOVEMENT", "CREDENTIAL_REQUEST", "REMOTE_ACCESS")
CUE_TYPES = PRESSURE_TACTICS + HARM_REQUESTS
COERCION = frozenset({"THREAT", "SECRECY_DEMAND", "DONT_HANG_UP"})

VERDICTS = ("NORMAL", "UNCLEAR", "LIKELY_SCAM", "SCAM")
VERDICT_SCORES = {"NORMAL": 0, "UNCLEAR": 25, "LIKELY_SCAM": 60, "SCAM": 90}  # the risk meter, 0 to 100
SCENARIOS = (
    "digital_arrest", "investment", "job_task", "kyc_account", "lottery_prize", "customer_care_refund",
    "sextortion", "relative_emergency", "sent_by_mistake", "other_scam", "none",
)
STAGES = ("opening", "pretext", "pressure", "extraction")

NONE = "none"
WARN = "raise_warning"
SPEAK = "speak_intervention"


@dataclass(frozen=True)
class Assessment:
    """The guardian's judgement of the whole call so far. Enum values and a number only: never words from the call."""

    verdict: str
    scenario: str
    stage: str
    evidence: tuple[str, ...]  # every tactic heard so far in the call
    confidence: float  # in the verdict, 0.0 to 1.0

    def __post_init__(self) -> None:
        for value, allowed in ((self.verdict, VERDICTS), (self.scenario, SCENARIOS), (self.stage, STAGES)):
            if value not in allowed:
                raise ValueError(f"unknown value: {value}")
        unknown = set(self.evidence) - set(CUE_TYPES)
        if unknown:
            raise ValueError(f"unknown cue type: {sorted(unknown)}")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be between 0 and 1")


@dataclass
class Cue:
    """A tactic first heard at `timestamp`. Each tactic is kept once per call (until the user resets)."""

    cue_type: str
    confidence: float
    timestamp: float


@dataclass
class RiskEngine:
    session_id: str
    clock: Callable[[], float] = time.monotonic
    cues: list[Cue] = field(default_factory=list)
    latest: Assessment | None = None
    cooldown_until: float = 0.0
    medium_threshold: int = settings.medium_threshold  # silent on-screen warning (LIKELY_SCAM and SCAM)
    high_threshold: int = settings.high_threshold  # the meter's red zone
    min_confidence: float = settings.min_confidence  # verdicts below this are not acted on
    speak_confidence: float = settings.speak_confidence  # a SCAM verdict needs this much to speak
    cooldown_seconds: float = settings.cooldown_seconds

    def categories(self) -> set[str]:
        return {c.cue_type for c in self.cues}

    @property
    def score(self) -> int:
        return VERDICT_SCORES[self.latest.verdict] if self.latest else 0

    def in_cooldown(self) -> bool:
        return self.clock() < self.cooldown_until

    def assess(self, assessment: Assessment) -> tuple[str, list[str]]:
        """Take a new assessment. Returns the decision and the tactics recorded for the first time.

        A low-confidence assessment is ignored entirely. Evidence is recorded only when the call is judged anything
        but NORMAL: the tactics a genuine call happens to contain (a police caller, a delivery OTP) are not kept.
        Nothing is lost by this, because every assessment lists all the tactics heard so far in the call.
        """
        if assessment.confidence < self.min_confidence:
            return NONE, []
        self.latest = assessment
        new: list[str] = []
        if assessment.verdict != "NORMAL":
            known = self.categories()
            new = [c for c in dict.fromkeys(assessment.evidence) if c not in known]
            now = self.clock()
            self.cues.extend(Cue(c, assessment.confidence, now) for c in new)
        return self.decide(), new

    def evidence_supports_speech(self) -> bool:
        heard = self.categories()
        return bool(heard & set(HARM_REQUESTS)) or len(heard & COERCION) >= 2

    def decide(self) -> str:
        if self.in_cooldown() or self.latest is None:
            return NONE
        if (
            self.latest.verdict == "SCAM"
            and self.latest.confidence >= self.speak_confidence
            and self.evidence_supports_speech()
        ):
            return SPEAK
        if self.score >= self.medium_threshold:
            return WARN
        return NONE

    def reset(self) -> int:
        """User tapped 'Stop' or 'Not a Scam'. Clears the assessment and evidence, starts cooldown."""
        self.cues.clear()
        self.latest = None
        self.cooldown_until = self.clock() + self.cooldown_seconds
        return self.score
