"""Stand-in for a bank's fraud-alert intake. In memory only; receives cue types and a session id, never call content."""
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/mock-bank")
_alerts: list[dict[str, Any]] = []


class BankAlert(BaseModel):
    session_id: str
    cue_types: list[str]


def record_alert(alert: dict[str, Any]) -> dict[str, Any]:
    stored = {"id": uuid.uuid4().hex, "received_at": datetime.now(UTC).isoformat(), **alert}
    _alerts.append(stored)
    return stored


async def send_alert(alert: dict[str, Any]) -> None:
    """In-process bank client used by SessionTools.alert_bank. A deployed bank would be an HTTP POST."""
    record_alert(alert)


@router.post("/alerts")
async def post_alert(alert: BankAlert) -> dict[str, Any]:
    return record_alert(alert.model_dump())


@router.get("/alerts")
async def list_alerts() -> list[dict[str, Any]]:
    return list(_alerts)
