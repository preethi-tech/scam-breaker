"""Storage for the minimal records ScamBreaker keeps. Never audio, never transcript text.

Collections (all top-level, matching Firestore so TTL works):
- sessions:         user_id, max_risk_score, outcome, started_at, ended_at, expireAt
- cue_logs:         session_id, cue_type, timestamp, expireAt   (nothing else, ever)
- alerts:           user_id, session_id, summary (built from cue types), cue_types, created_at, expireAt
- users:            profile (name, phone, city) for the 1930 report draft
- trusted_contacts: user_id, name, phone, relation
`user_id` on sessions and alerts is the anonymous Firebase uid; it is what makes Delete Everything possible.
"""
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from server.config import settings

PROFILE_FIELDS = ("name", "phone", "city")
CONTACT_FIELDS = ("name", "phone", "relation")


def utcnow() -> datetime:
    return datetime.now(UTC)


class Repository(Protocol):
    async def start_session(self, session_id: str, user_id: str) -> None: ...
    async def end_session(self, session_id: str, max_risk_score: int, outcome: str) -> None: ...
    async def add_cue_log(self, session_id: str, cue_type: str) -> None: ...
    async def session_cue_logs(self, session_id: str) -> list[dict[str, Any]]: ...
    async def add_alert(self, user_id: str, session_id: str, summary: str, cue_types: list[str]) -> str: ...
    async def get_alert(self, alert_id: str) -> dict[str, Any] | None: ...
    async def get_profile(self, user_id: str) -> dict[str, str]: ...
    async def put_profile(self, user_id: str, profile: dict[str, str]) -> dict[str, str]: ...
    async def list_trusted_contacts(self, user_id: str) -> list[dict[str, Any]]: ...
    async def add_trusted_contact(self, user_id: str, contact: dict[str, str]) -> dict[str, Any]: ...
    async def counts(self, user_id: str) -> dict[str, int]: ...
    async def delete_user_data(self, user_id: str) -> dict[str, int]: ...


class InMemoryRepository:
    """Process-memory store with the same shape as Firestore. Used by tests and local runs."""

    def __init__(self, retention_days: int = settings.retention_days) -> None:
        self.retention = timedelta(days=retention_days)
        self.users: dict[str, dict[str, Any]] = {}
        self.trusted_contacts: dict[str, dict[str, Any]] = {}
        self.sessions: dict[str, dict[str, Any]] = {}
        self.cue_logs: dict[str, dict[str, Any]] = {}
        self.alerts: dict[str, dict[str, Any]] = {}

    def collections(self) -> dict[str, dict[str, dict[str, Any]]]:
        """Every stored document, by collection. Used by privacy checks to scan for leaks."""
        return {
            "users": self.users,
            "trusted_contacts": self.trusted_contacts,
            "sessions": self.sessions,
            "cue_logs": self.cue_logs,
            "alerts": self.alerts,
        }

    def _expire_at(self, now: datetime) -> datetime:
        return now + self.retention

    async def start_session(self, session_id: str, user_id: str) -> None:
        now = utcnow()
        self.sessions[session_id] = {
            "user_id": user_id,
            "max_risk_score": 0,
            "outcome": "in_progress",
            "started_at": now,
            "ended_at": None,
            "expireAt": self._expire_at(now),
        }

    async def end_session(self, session_id: str, max_risk_score: int, outcome: str) -> None:
        doc = self.sessions.get(session_id)
        if doc is not None:
            doc.update(max_risk_score=max_risk_score, outcome=outcome, ended_at=utcnow())

    async def add_cue_log(self, session_id: str, cue_type: str) -> None:
        now = utcnow()
        self.cue_logs[uuid.uuid4().hex] = {
            "session_id": session_id,
            "cue_type": cue_type,
            "timestamp": now,
            "expireAt": self._expire_at(now),
        }

    async def session_cue_logs(self, session_id: str) -> list[dict[str, Any]]:
        logs = [d for d in self.cue_logs.values() if d["session_id"] == session_id]
        return sorted(logs, key=lambda d: d["timestamp"])

    async def add_alert(self, user_id: str, session_id: str, summary: str, cue_types: list[str]) -> str:
        now = utcnow()
        alert_id = uuid.uuid4().hex
        self.alerts[alert_id] = {
            "user_id": user_id,
            "session_id": session_id,
            "summary": summary,
            "cue_types": list(cue_types),
            "created_at": now,
            "expireAt": self._expire_at(now),
        }
        return alert_id

    async def get_alert(self, alert_id: str) -> dict[str, Any] | None:
        doc = self.alerts.get(alert_id)
        return {"id": alert_id, **doc} if doc else None

    async def get_profile(self, user_id: str) -> dict[str, str]:
        return dict(self.users.get(user_id, {}))

    async def put_profile(self, user_id: str, profile: dict[str, str]) -> dict[str, str]:
        clean = {k: str(profile[k])[:100] for k in PROFILE_FIELDS if profile.get(k)}
        self.users[user_id] = clean
        return dict(clean)

    async def list_trusted_contacts(self, user_id: str) -> list[dict[str, Any]]:
        return [{"id": k, **v} for k, v in self.trusted_contacts.items() if v["user_id"] == user_id]

    async def add_trusted_contact(self, user_id: str, contact: dict[str, str]) -> dict[str, Any]:
        contact_id = uuid.uuid4().hex
        doc = {"user_id": user_id, **{k: str(contact.get(k, ""))[:100] for k in CONTACT_FIELDS}}
        self.trusted_contacts[contact_id] = doc
        return {"id": contact_id, **doc}

    def _user_session_ids(self, user_id: str) -> set[str]:
        return {k for k, v in self.sessions.items() if v["user_id"] == user_id}

    async def counts(self, user_id: str) -> dict[str, int]:
        session_ids = self._user_session_ids(user_id)
        return {
            "sessions": len(session_ids),
            "cue_logs": sum(d["session_id"] in session_ids for d in self.cue_logs.values()),
            "alerts": sum(d["user_id"] == user_id for d in self.alerts.values()),
        }

    async def delete_user_data(self, user_id: str) -> dict[str, int]:
        """Delete Everything: immediate, does not rely on TTL. Profile and contacts are kept."""
        session_ids = self._user_session_ids(user_id)
        cue_ids = [k for k, v in self.cue_logs.items() if v["session_id"] in session_ids]
        alert_ids = [k for k, v in self.alerts.items() if v["user_id"] == user_id]
        for k in cue_ids:
            del self.cue_logs[k]
        for k in alert_ids:
            del self.alerts[k]
        for k in session_ids:
            del self.sessions[k]
        return {"sessions": len(session_ids), "cue_logs": len(cue_ids), "alerts": len(alert_ids)}
