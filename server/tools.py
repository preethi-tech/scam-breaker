"""Tools driven by the guardian's assessments.

The model judges the whole call and reports an Assessment through assess_call. The risk engine decides; this module
acts on its decision. The model never decides to speak on its own. Alerts and reports are built from the scam type,
tactic types and timestamps only: no quotes, no transcript, no audio.
"""
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from server import metrics
from server.bridge import Bridge
from server.repository import Repository
from server.risk_engine import CHECK, SPEAK, WARN, Assessment, RiskEngine

log = logging.getLogger("scambreaker.tools")

IST = timezone(timedelta(hours=5, minutes=30), "IST")

# Plain-language description of each cue, used in family alerts and the 1930 report.
CUE_PHRASES = {
    "AUTHORITY_CLAIM": "claimed to be an official (police, a government agency, a bank or customer care)",
    "THREAT": "threatened the user (arrest, a blocked account or SIM, or leaked photos)",
    "SECRECY_DEMAND": "told the user to keep the call secret",
    "DONT_HANG_UP": "told the user not to hang up",
    "URGENCY": "pressured the user to act within minutes",
    "LURE": "offered a prize, refund, job or guaranteed returns",
    "MONEY_MOVEMENT": "asked the user to send or pay money",
    "CREDENTIAL_REQUEST": "asked for an OTP, PIN, card details or password",
    "REMOTE_ACCESS": "asked the user to install an app, share the screen or open a link",
}

# The kind of scam, as it reads in a sentence: "Possible {name} scam call."
SCENARIO_NAMES = {
    "digital_arrest": "digital arrest",
    "investment": "investment",
    "job_task": "part-time job",
    "kyc_account": "KYC or account-block",
    "lottery_prize": "lottery or prize",
    "customer_care_refund": "fake customer care",
    "sextortion": "sextortion",
    "relative_emergency": "relative-in-trouble",
    "sent_by_mistake": "'money sent by mistake'",
}

UiSink = Callable[[dict[str, Any]], Awaitable[None]]
BankClient = Callable[[dict[str, Any]], Awaitable[None]]
Intervener = Callable[[str], Awaitable[None]]
Nudger = Callable[[], Awaitable[bool]]  # plays the recorded "call them back first"; False if there is no recording


def scam_kind(scenario: str | None) -> str:
    name = SCENARIO_NAMES.get(scenario or "")
    return f"{name} scam" if name else "scam"


def family_summary(cue_types: list[str], scenario: str | None = None) -> str:
    signs = "; ".join(CUE_PHRASES[c] for c in cue_types)
    return f"Possible {scam_kind(scenario)} call." + (f" The caller {signs}." if signs else "")


def format_report(
    session_id: str, profile: dict[str, str], cue_logs: list[dict[str, Any]], scenario: str | None = None,
    summary: str | None = None,
) -> str:
    first_seen: dict[str, datetime] = {}
    for doc in cue_logs:
        first_seen.setdefault(doc["cue_type"], doc["timestamp"])
    signs = [f"- {ts.astimezone(IST):%H:%M:%S} IST: the caller {CUE_PHRASES[c]}" for c, ts in first_seen.items()]
    call_date = f"{min(first_seen.values()).astimezone(IST):%d %b %Y}" if first_seen else "[date of the call]"
    return "\n".join([
        "Draft complaint for the National Cyber Crime Helpline (call 1930 or file at cybercrime.gov.in)",
        "",
        f"Name: {profile.get('name') or '[your name]'}",
        f"Phone: {profile.get('phone') or '[your phone number]'}",
        f"City: {profile.get('city') or '[your city]'}",
        f"Date of call: {call_date}",
        "Caller's number: [the number that called you]",
        f"Type of fraud (as assessed during the call): {scam_kind(scenario)}",
        "",
        *([f"Summary: {summary}", ""] if summary else []),
        "Warning signs detected during the call:",
        *(signs or ["- [none recorded]"]),
        "",
        "Money lost: [amount and date, or 'none']",
        "Transaction details: [UTR or reference numbers, if any]",
        "Anything else you remember: [add it here]",
        "",
        f"Reference: ScamBreaker session {session_id}. No audio or transcript of this call was kept.",
    ])


class SessionTools:
    """The tool set for one call. Holds the call's risk engine; all state is in memory."""

    def __init__(
        self,
        session_id: str,
        user_id: str,
        language: str,
        repo: Repository,
        ui: UiSink,
        bridge: Bridge,
        bank: BankClient,
        engine: RiskEngine | None = None,
    ) -> None:
        self.session_id = session_id
        self.user_id = user_id
        self.language = language
        self.repo = repo
        self.ui = ui
        self.bridge = bridge
        self.bank = bank
        self.engine = engine or RiskEngine(session_id)
        self.intervene: Intervener | None = None  # set once the guardian backend exists
        self.nudge: Nudger | None = None  # set by the call builder when a recorded nudge exists
        self.checked = False
        self.scenario: str | None = None  # the latest kind of scam the guardian named, for alerts and the report
        self.warned = False
        self.intervened = False
        self.max_score = 0
        self.outcome = "clear"
        self.report: str | None = None

    async def assess(self, assessment: Assessment) -> str:
        """Take the guardian's latest judgement of the call, act on the decision, then keep the minimal cue log.

        The cue log is saved after the warning has been sent, so a database write never delays it. The 1930 report
        reads the cue log, so it is drafted after the save.
        """
        arrived = metrics.now()
        decision, new = self.engine.assess(assessment)
        if new:
            metrics.mark(self.session_id, "cue_received")
        metrics.mark(self.session_id, "decision")
        if decision == SPEAK and not self.intervened:
            self._mark_speak_path(arrived)
        log.info(  # labels only: what the model judged and cited, so a false alarm can be traced afterwards
            "assessment session=%s verdict=%s scenario=%s stage=%s decision=%s user=%s confidence=%.2f",
            self.session_id, assessment.verdict, assessment.scenario, assessment.stage, decision,
            assessment.user_response, assessment.confidence,
        )
        for cue_type in new:
            log.info("cue session=%s type=%s", self.session_id, cue_type)
            await self.ui({"type": "cue", "cue_type": cue_type, "confidence": assessment.confidence})
        if assessment.confidence < self.engine.min_confidence:
            return decision
        if assessment.verdict != "NORMAL" and assessment.scenario not in ("none", "other_scam"):
            self.scenario = assessment.scenario
        self.max_score = max(self.max_score, self.engine.score)
        await self.ui({
            "type": "assessment",
            "verdict": assessment.verdict,
            "scenario": assessment.scenario,
            "stage": assessment.stage,
            "confidence": assessment.confidence,
        })
        await self._push_risk()
        spoke = False
        if decision == WARN and not self.warned:
            await self.raise_warning()
        elif decision == CHECK and not self.checked:
            await self.check_first()
        elif decision == SPEAK and not self.intervened:
            spoke = await self.speak_intervention(self.language)
        await self._save_cue_log(new, timed=spoke)
        if spoke:
            await self.alert_family()
            await self.alert_bank()
            self.report = await self.draft_report()
        return decision

    def _mark_speak_path(self, arrived: float) -> None:
        """Timestamps of the hops behind the decision to speak: sentence end, assessment in, decision."""
        if self.bridge.sentence_end is not None:
            metrics.mark_at(self.session_id, "speak_sentence_end", self.bridge.sentence_end)
        metrics.mark_at(self.session_id, "speak_assessment_in", arrived)
        metrics.mark(self.session_id, "speak_decision")

    async def _save_cue_log(self, cue_types: list[str], timed: bool) -> None:
        started = metrics.now()
        for cue_type in cue_types:
            await self.repo.add_cue_log(self.session_id, cue_type)
        if timed:
            metrics.note(self.session_id, "cue_log_save_ms", round((metrics.now() - started) * 1000))

    async def raise_warning(self) -> None:
        """Silent on-screen banner. No audio."""
        self.warned = True
        if self.outcome == "clear":
            self.outcome = "warned"
        log.info("warning session=%s score=%d", self.session_id, self.engine.score)
        await self.ui({"type": "warning", "score": self.engine.score})

    async def check_first(self) -> None:
        """Someone who sounds familiar, on a new number, asking for money: a card that says to call them back on the
        saved number first, and the same line spoken once, without a hold, unless the user is already checking."""
        self.checked = True
        if self.outcome in ("clear", "warned"):
            self.outcome = "checked"
        nudged = False
        if self.engine.nudge_needed() and self.nudge is not None:
            nudged = await self.nudge()
        log.info("check_first session=%s nudge=%s", self.session_id, nudged)
        await self.ui({"type": "check_first", "score": self.engine.score, "nudge": nudged})

    async def speak_intervention(self, language: str) -> bool:
        """Open the gate and ask the guardian to whisper. Refused unless the engine says SPEAK."""
        if self.engine.decide() != SPEAK or self.intervene is None:
            return False
        self.intervened = True
        self.outcome = "intervened"
        metrics.mark(self.session_id, "speak")
        self.bridge.start_intervention()
        log.info("intervention session=%s language=%s", self.session_id, language)
        await self.ui({"type": "intervention", "state": "started", "language": language})
        await self.intervene(language)
        return True

    async def alert_family(self) -> str:
        cue_types = self._cue_types_in_order()
        summary = family_summary(cue_types, self.scenario)
        alert_id = await self.repo.add_alert(self.user_id, self.session_id, summary, cue_types)
        contacts = await self.repo.list_trusted_contacts(self.user_id)
        log.info("family_alert session=%s contacts=%d", self.session_id, len(contacts))
        await self.ui({
            "type": "alert",
            "alert_id": alert_id,
            "summary": summary,
            "cue_types": cue_types,
            "contacts": [{"name": c["name"], "phone": c["phone"]} for c in contacts],
        })
        return alert_id

    async def alert_bank(self) -> None:
        await self.bank({"session_id": self.session_id, "cue_types": self._cue_types_in_order(),
                         "scenario": self.scenario})
        log.info("bank_alert session=%s", self.session_id)

    async def draft_report(self, summary: str | None = None) -> str:
        profile = await self.repo.get_profile(self.user_id)
        cue_logs = await self.repo.session_cue_logs(self.session_id)
        return format_report(self.session_id, profile, cue_logs, self.scenario, summary)

    def labels(self) -> tuple[str | None, list[str]]:
        """All the report agent is ever given: the kind of scam and the tactic types. No words from the call."""
        return self.scenario, self._cue_types_in_order()

    async def user_stop(self) -> None:
        """'Stop' or 'Not a Scam': assessment and evidence cleared, cooldown, gate closed, call off hold."""
        self.engine.reset()
        self.bridge.end_intervention()
        self.warned = self.intervened = self.checked = False
        self.outcome = "user_stopped"
        log.info("reset session=%s", self.session_id)
        await self._push_risk()

    async def hangup(self) -> None:
        self.bridge.end_intervention()
        await self.repo.end_session(self.session_id, self.max_score, self.outcome)
        latency = metrics.latency(self.session_id)
        # One line per call for the Cloud Monitoring dashboard. Numbers and ids only: no words, no audio.
        log.info(
            "call_summary session=%s outcome=%s max_score=%d seconds=%d first_cue_ms=%s speak_ms=%s",
            self.session_id, self.outcome, self.max_score, metrics.call_seconds(self.session_id),
            latency.get("first_cue_ms", "-"), latency.get("speak_ms", "-"),
        )
        await self.ui({
            "type": "ended",
            "outcome": self.outcome,
            "max_risk_score": self.max_score,
            "latency": latency,
        })

    def _cue_types_in_order(self) -> list[str]:
        return list(dict.fromkeys(c.cue_type for c in self.engine.cues))

    async def _push_risk(self) -> None:
        score, engine = self.engine.score, self.engine
        level = "high" if score >= engine.high_threshold else "medium" if score >= engine.medium_threshold else "low"
        await self.ui({
            "type": "risk",
            "score": score,
            "level": level,
            "cues": sorted(self.engine.categories()),
            "cooldown": self.engine.in_cooldown(),
        })
