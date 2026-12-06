"""Deterministic decision policy for ScamBreaker.

Pure logic, no audio, no cloud. The guardian (Gemini Live, or the scripted stand-in) judges the whole conversation
after each turn and reports an Assessment: a verdict, the kind of scam, how far the scam script has got, the
caller's tactics heard so far as evidence, and how the user is responding. This module decides what to do with it:
stay silent, show a warning, ask the user to check who is calling, or speak.

The model's judgement is semantic; the decision to speak is not the model's alone. Speech needs a confident SCAM
verdict AND evidence that the call is harmful: a harmful request, or two forms of coercion. A wrong verdict without
that evidence can at most show a silent warning.

Someone who sounds like family or a friend, often "from a new number", asking for money is the hardest call: the
genuine call and the scam use the same words. The user recognising the voice proves nothing (voices are cloned,
"new number" is the scam's opening line), so it never lowers the risk. What separates them is a check the scammer
cannot pass: calling back on the saved number, or a video call. So while such a call shows no sign beyond money,
urgency and secrecy, the response is CHECK: a medium risk, a card and one spoken "call them back first" nudge,
with no hold. Merely being "someone new on a new number", with no request yet, is nothing to act on: the meter
stays light and the call stays silent until there is an ask. It becomes a full intervention as soon as the
caller threatens, claims authority, asks for a code or an app, or keeps the user on the line.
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
# Signs a family member or friend never needs: they take a "someone you know" call to a full intervention.
ESCALATION = frozenset({"AUTHORITY_CLAIM", "THREAT", "DONT_HANG_UP", "CREDENTIAL_REQUEST", "REMOTE_ACCESS"})
FAMILIAR_PRETEXT = "relative_emergency"
# How the user responds, as heard on their side of the call. VERIFYING: calls back on a known number, video calls,
# asks something only the real person would know, checks with family or the bank. COMPLYING: reads out a code or
# card details, says they are sending money or installing an app now.
USER_RESPONSES = ("NONE", "VERIFYING", "COMPLYING")
CHECK_SCORE = 55  # the meter for a "someone you know, new number" call: medium, never red
NO_ASK_SCORE = 25  # the same call before the caller has asked for anything: light

VERDICTS = ("NORMAL", "UNCLEAR", "LIKELY_SCAM", "SCAM")
VERDICT_SCORES = {"NORMAL": 0, "UNCLEAR": 25, "LIKELY_SCAM": 60, "SCAM": 90}  # the risk meter, 0 to 100
SCENARIOS = (
    "digital_arrest", "investment", "job_task", "kyc_account", "lottery_prize", "customer_care_refund",
    "sextortion", "relative_emergency", "sent_by_mistake", "other_scam", "none",
)
STAGES = ("opening", "pretext", "pressure", "extraction")

NONE = "none"
WARN = "raise_warning"
CHECK = "check_first"
SPEAK = "speak_intervention"


@dataclass(frozen=True)
class Assessment:
    """The guardian's judgement of the whole call so far. Enum values and a number only: never words from the call."""

    verdict: str
    scenario: str
    stage: str
    evidence: tuple[str, ...]  # every tactic heard so far in the call
    confidence: float  # in the verdict, 0.0 to 1.0
    user_response: str = "NONE"  # how the user is responding, from their side of the call

    def __post_init__(self) -> None:
        for value, allowed in (
            (self.verdict, VERDICTS), (self.scenario, SCENARIOS), (self.stage, STAGES),
            (self.user_response, USER_RESPONSES),
        ):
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
    user_seen: set[str] = field(default_factory=set)  # VERIFYING and COMPLYING, once heard, until a reset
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
        if self.latest is None:
            return 0
        score = VERDICT_SCORES[self.latest.verdict]
        if self.familiar_call():
            return min(score, CHECK_SCORE if self.cues else NO_ASK_SCORE)
        return score

    def familiar_call(self) -> bool:
        """Someone who sounds like family or a friend asks for help, with nothing a real one would never need."""
        return (
            self.latest is not None
            and self.latest.scenario == FAMILIAR_PRETEXT
            and not self.categories() & ESCALATION
        )

    def nudge_needed(self) -> bool:
        """The spoken "call them back first" is for a user who is not already checking."""
        return "VERIFYING" not in self.user_seen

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
        if assessment.user_response != "NONE":
            self.user_seen.add(assessment.user_response)
        new: list[str] = []
        if assessment.verdict != "NORMAL":
            known = self.categories()
            new = [c for c in dict.fromkeys(assessment.evidence) if c not in known]
            now = self.clock()
            self.cues.extend(Cue(c, assessment.confidence, now) for c in new)
        return self.decide(), new

    def evidence_supports_speech(self) -> bool:
        heard = self.categories()
        complying = "COMPLYING" in self.user_seen  # the user is already acting on the caller's request
        return bool(heard & set(HARM_REQUESTS)) or len(heard & COERCION) >= 2 or complying

    def decide(self) -> str:
        if self.in_cooldown() or self.latest is None:
            return NONE
        if self.familiar_call():
            return CHECK if self.cues and self.latest.verdict in ("LIKELY_SCAM", "SCAM") else NONE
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
        self.user_seen.clear()
        self.latest = None
        self.cooldown_until = self.clock() + self.cooldown_seconds
        return self.score
