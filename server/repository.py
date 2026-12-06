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
        """Delete Everything: immediate, does not rely on TTL. Calls, signs, alerts, trusted contacts and profile."""
        session_ids = self._user_session_ids(user_id)
        contact_ids = [k for k, v in self.trusted_contacts.items() if v["user_id"] == user_id]
        had_profile = self.users.pop(user_id, None) is not None
        for k in contact_ids:
            del self.trusted_contacts[k]
        cue_ids = [k for k, v in self.cue_logs.items() if v["session_id"] in session_ids]
        alert_ids = [k for k, v in self.alerts.items() if v["user_id"] == user_id]
        for k in cue_ids:
            del self.cue_logs[k]
        for k in alert_ids:
            del self.alerts[k]
        for k in session_ids:
            del self.sessions[k]
        return {
            "sessions": len(session_ids), "cue_logs": len(cue_ids), "alerts": len(alert_ids),
            "contacts": len(contact_ids), "profile": int(had_profile),
        }


class FirestoreRepository:
    """Async Firestore with the same shape as InMemoryRepository.

    Only the backend touches Firestore (Admin access through ADC; client rules deny everything). Uses the emulator
    when FIRESTORE_EMULATOR_HOST is set. Collections are top-level because TTL does not reach subcollections.
    """

    IN_QUERY_LIMIT = 30  # Firestore's maximum for an "in" filter
    BATCH_LIMIT = 400  # below Firestore's 500 writes per batch

    def __init__(self, project: str | None = None, retention_days: int = settings.retention_days) -> None:
        self._project = project or settings.project or None
        self._client: Any = None
        self.retention = timedelta(days=retention_days)

    @property
    def db(self) -> Any:
        # Created on first use, inside the running event loop: an async gRPC client made at import time
        # (as `app = create_app()` would) is bound to the wrong loop and fails with CancelledError.
        if self._client is None:
            from google.cloud import firestore

            self._client = firestore.AsyncClient(project=self._project)
        return self._client

    def _where(self, collection: str, field: str, op: str, value: Any) -> Any:
        from google.cloud.firestore_v1.base_query import FieldFilter

        return self.db.collection(collection).where(filter=FieldFilter(field, op, value))

    async def start_session(self, session_id: str, user_id: str) -> None:
        now = utcnow()
        await self.db.collection("sessions").document(session_id).set({
            "user_id": user_id,
            "max_risk_score": 0,
            "outcome": "in_progress",
            "started_at": now,
            "ended_at": None,
            "expireAt": now + self.retention,
        })

    async def end_session(self, session_id: str, max_risk_score: int, outcome: str) -> None:
        from google.api_core.exceptions import NotFound

        try:  # the user may have deleted everything during the call: do not recreate the session
            await self.db.collection("sessions").document(session_id).update(
                {"max_risk_score": max_risk_score, "outcome": outcome, "ended_at": utcnow()}
            )
        except NotFound:
            pass

    async def add_cue_log(self, session_id: str, cue_type: str) -> None:
        now = utcnow()
        await self.db.collection("cue_logs").document(uuid.uuid4().hex).set(
            {"session_id": session_id, "cue_type": cue_type, "timestamp": now, "expireAt": now + self.retention}
        )

    async def session_cue_logs(self, session_id: str) -> list[dict[str, Any]]:
        # Sorted here, not in the query, so no composite index is needed.
        logs = [d.to_dict() async for d in self._where("cue_logs", "session_id", "==", session_id).stream()]
        return sorted(logs, key=lambda d: d["timestamp"])

    async def add_alert(self, user_id: str, session_id: str, summary: str, cue_types: list[str]) -> str:
        now = utcnow()
        alert_id = uuid.uuid4().hex
        await self.db.collection("alerts").document(alert_id).set({
            "user_id": user_id,
            "session_id": session_id,
            "summary": summary,
            "cue_types": list(cue_types),
            "created_at": now,
            "expireAt": now + self.retention,
        })
        return alert_id

    async def get_alert(self, alert_id: str) -> dict[str, Any] | None:
        snap = await self.db.collection("alerts").document(alert_id).get()
        return {"id": alert_id, **snap.to_dict()} if snap.exists else None

    async def get_profile(self, user_id: str) -> dict[str, str]:
        snap = await self.db.collection("users").document(user_id).get()
        return snap.to_dict() if snap.exists else {}

    async def put_profile(self, user_id: str, profile: dict[str, str]) -> dict[str, str]:
        clean = {k: str(profile[k])[:100] for k in PROFILE_FIELDS if profile.get(k)}
        await self.db.collection("users").document(user_id).set(clean)
        return dict(clean)

    async def list_trusted_contacts(self, user_id: str) -> list[dict[str, Any]]:
        query = self._where("trusted_contacts", "user_id", "==", user_id)
        return [{"id": d.id, **d.to_dict()} async for d in query.stream()]

    async def add_trusted_contact(self, user_id: str, contact: dict[str, str]) -> dict[str, Any]:
        contact_id = uuid.uuid4().hex
        doc = {"user_id": user_id, **{k: str(contact.get(k, ""))[:100] for k in CONTACT_FIELDS}}
        await self.db.collection("trusted_contacts").document(contact_id).set(doc)
        return {"id": contact_id, **doc}

    async def _refs(self, collection: str, field: str, values: list[str]) -> list[Any]:
        refs = []
        for i in range(0, len(values), self.IN_QUERY_LIMIT):
            query = self._where(collection, field, "in", values[i : i + self.IN_QUERY_LIMIT])
            refs += [d.reference async for d in query.stream()]
        return refs

    async def _user_refs(self, user_id: str) -> dict[str, list[Any]]:
        sessions = [d.reference async for d in self._where("sessions", "user_id", "==", user_id).stream()]
        cue_logs = await self._refs("cue_logs", "session_id", [r.id for r in sessions])
        alerts = [d.reference async for d in self._where("alerts", "user_id", "==", user_id).stream()]
        return {"sessions": sessions, "cue_logs": cue_logs, "alerts": alerts}

    async def counts(self, user_id: str) -> dict[str, int]:
        return {k: len(v) for k, v in (await self._user_refs(user_id)).items()}

    async def delete_user_data(self, user_id: str) -> dict[str, int]:
        """Delete Everything: immediate batched deletes, does not rely on TTL. Calls, signs, alerts, trusted
        contacts and profile."""
        refs = await self._user_refs(user_id)
        contacts = [d.reference async for d in self._where("trusted_contacts", "user_id", "==", user_id).stream()]
        profile = self.db.collection("users").document(user_id)
        had_profile = (await profile.get()).exists
        everything = refs["cue_logs"] + refs["alerts"] + refs["sessions"] + contacts
        if had_profile:
            everything.append(profile)
        for i in range(0, len(everything), self.BATCH_LIMIT):
            batch = self.db.batch()
            for ref in everything[i : i + self.BATCH_LIMIT]:
                batch.delete(ref)
            await batch.commit()
        return {**{k: len(v) for k, v in refs.items()}, "contacts": len(contacts), "profile": int(had_profile)}


def create_repository(kind: str = settings.repository) -> Repository:
    if kind == "memory":
        return InMemoryRepository()
    if kind == "firestore":
        return FirestoreRepository()
    raise ValueError(f"unknown REPOSITORY: {kind!r} (use memory or firestore)")
