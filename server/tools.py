"""Tools driven by the guardian's cue reports.

The model only reports cues through log_cue. The risk engine decides; this module acts on its
decision. The model never decides to speak. Alerts and reports are built from cue types and
timestamps only: no quotes, no transcript, no audio.
"""
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from server import metrics
from server.bridge import Bridge
from server.repository import Repository
from server.risk_engine import CUE_TYPES, SPEAK, WARN, RiskEngine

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

UiSink = Callable[[dict[str, Any]], Awaitable[None]]
BankClient = Callable[[dict[str, Any]], Awaitable[None]]
Intervener = Callable[[str], Awaitable[None]]


def family_summary(cue_types: list[str]) -> str:
    return "Possible scam call. The caller " + "; ".join(CUE_PHRASES[c] for c in cue_types) + "."


def format_report(session_id: str, profile: dict[str, str], cue_logs: list[dict[str, Any]]) -> str:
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
        "",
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
        self.reset_guardian: Callable[[], Awaitable[None]] | None = None  # lets it report every cue type again
        self.warned = False
        self.intervened = False
        self.max_score = 0
        self.outcome = "clear"
        self.report: str | None = None

    async def log_cue(self, cue_type: str, confidence: float) -> str:
        """Validate a cue, update the engine, keep the minimal cue log, and act on the decision."""
        if cue_type not in CUE_TYPES:
            raise ValueError(f"unknown cue type: {cue_type}")
        if not 0.0 <= confidence <= 1.0:
            raise ValueError("confidence must be between 0 and 1")
        metrics.mark(self.session_id, "cue_received")
        decision = self.engine.add_cue(cue_type, confidence)
        metrics.mark(self.session_id, "decision")
        log.info("cue session=%s type=%s decision=%s", self.session_id, cue_type, decision)
        if confidence < self.engine.min_confidence:
            return decision
        await self.repo.add_cue_log(self.session_id, cue_type)
        self.max_score = max(self.max_score, self.engine.score)
        await self.ui({"type": "cue", "cue_type": cue_type, "confidence": confidence})
        await self._push_risk()
        if decision == WARN and not self.warned:
            await self.raise_warning()
        elif decision == SPEAK and not self.intervened and await self.speak_intervention(self.language):
            await self.alert_family()
            await self.alert_bank()
            self.report = await self.draft_report()
        return decision

    async def raise_warning(self) -> None:
        """Silent on-screen banner. No audio."""
        self.warned = True
        if self.outcome == "clear":
            self.outcome = "warned"
        log.info("warning session=%s score=%d", self.session_id, self.engine.score)
        await self.ui({"type": "warning", "score": self.engine.score})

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
        summary = family_summary(cue_types)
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
        await self.bank({"session_id": self.session_id, "cue_types": self._cue_types_in_order()})
        log.info("bank_alert session=%s", self.session_id)

    async def draft_report(self) -> str:
        profile = await self.repo.get_profile(self.user_id)
        cue_logs = await self.repo.session_cue_logs(self.session_id)
        return format_report(self.session_id, profile, cue_logs)

    async def user_stop(self) -> None:
        """'Stop' or 'Not a Scam': score to 0, cues cleared, cooldown, gate closed, call off hold."""
        self.engine.reset()
        self.bridge.end_intervention()
        self.warned = self.intervened = False
        self.outcome = "user_stopped"
        log.info("reset session=%s", self.session_id)
        if self.reset_guardian is not None:
            await self.reset_guardian()
        await self._push_risk()

    async def hangup(self) -> None:
        self.bridge.end_intervention()
        await self.repo.end_session(self.session_id, self.max_score, self.outcome)
        log.info("ended session=%s outcome=%s", self.session_id, self.outcome)
        await self.ui({
            "type": "ended",
            "outcome": self.outcome,
            "max_risk_score": self.max_score,
            "latency": metrics.latency(self.session_id),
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
