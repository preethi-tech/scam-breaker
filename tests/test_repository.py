"""One contract, three stores: every test runs on InMemoryRepository, on FirestoreRepository over an in-memory fake
of the Firestore client, and, with the emulator, on FirestoreRepository against real Firestore.

Firestore runs need: firebase emulators:start --only firestore   and   FIRESTORE_EMULATOR_HOST=localhost:8081
Each Firestore test uses its own throwaway demo project, so tests never see each other's data.
"""
import asyncio
import json
import os
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import uvicorn
import websockets
from fake_firestore import FakeFirestore

from server.main import create_app
from server.repository import FirestoreRepository, InMemoryRepository

SESSION_KEYS = {"user_id", "max_risk_score", "outcome", "started_at", "ended_at", "expireAt"}
CUE_LOG_KEYS = {"session_id", "cue_type", "timestamp", "expireAt"}


def emulator_repo() -> FirestoreRepository:
    if not os.getenv("FIRESTORE_EMULATOR_HOST"):
        pytest.skip("Firestore emulator not running (set FIRESTORE_EMULATOR_HOST=localhost:8081)")
    return FirestoreRepository(project=f"demo-sb-{uuid.uuid4().hex[:10]}")


def fake_firestore_repo() -> FirestoreRepository:
    repo = FirestoreRepository(project="demo-fake")
    repo._client = FakeFirestore()
    return repo


@pytest.fixture(params=["memory", "firestore-fake", pytest.param("firestore", marks=pytest.mark.emulator)])
def repo(request):
    makers = {"memory": InMemoryRepository, "firestore-fake": fake_firestore_repo, "firestore": emulator_repo}
    return makers[request.param]()


async def docs(repo, collection: str) -> list[dict]:
    if isinstance(repo, InMemoryRepository):
        return list(repo.collections()[collection].values())
    return [d.to_dict() async for d in repo.db.collection(collection).stream()]


def close_to(value: datetime, expected: datetime, slack: timedelta = timedelta(minutes=1)) -> bool:
    return abs(value - expected) < slack


async def test_session_lifecycle_keeps_only_the_minimal_fields(repo):
    await repo.start_session("s1", "u1")
    await repo.end_session("s1", 85, "intervened")
    [doc] = await docs(repo, "sessions")
    assert set(doc) == SESSION_KEYS
    assert (doc["user_id"], doc["max_risk_score"], doc["outcome"]) == ("u1", 85, "intervened")
    assert close_to(doc["expireAt"], datetime.now(UTC) + timedelta(days=7))


async def test_cue_logs_hold_exactly_four_fields_and_come_back_in_order(repo):
    await repo.start_session("s1", "u1")
    for cue in ("AUTHORITY_CLAIM", "THREAT", "MONEY_MOVEMENT"):
        await repo.add_cue_log("s1", cue)
    await repo.add_cue_log("other", "SECRECY_DEMAND")
    stored = await docs(repo, "cue_logs")
    assert all(set(d) == CUE_LOG_KEYS for d in stored)
    logs = await repo.session_cue_logs("s1")
    assert [d["cue_type"] for d in logs] == ["AUTHORITY_CLAIM", "THREAT", "MONEY_MOVEMENT"]
    assert all(close_to(d["expireAt"], d["timestamp"] + timedelta(days=7)) for d in logs)


async def test_alert_roundtrip(repo):
    alert_id = await repo.add_alert("u1", "s1", "Possible scam call.", ["THREAT"])
    alert = await repo.get_alert(alert_id)
    assert alert["id"] == alert_id and alert["summary"] == "Possible scam call."
    assert alert["cue_types"] == ["THREAT"] and "expireAt" in alert
    assert await repo.get_alert("missing") is None


async def test_profile_keeps_only_known_fields(repo):
    saved = await repo.put_profile("u1", {"name": "A. Kumar", "city": "Chennai", "aadhaar": "1234"})
    assert saved == {"name": "A. Kumar", "city": "Chennai"}
    assert await repo.get_profile("u1") == saved
    assert await repo.get_profile("nobody") == {}


async def test_trusted_contacts_are_per_user(repo):
    await repo.add_trusted_contact("u1", {"name": "Priya", "phone": "+91-90000-00000", "relation": "daughter"})
    await repo.add_trusted_contact("u2", {"name": "Ravi", "phone": "+91-90000-00001"})
    [mine] = await repo.list_trusted_contacts("u1")
    assert (mine["name"], mine["relation"], mine["user_id"]) == ("Priya", "daughter", "u1") and mine["id"]


async def test_delete_everything_is_immediate_and_per_user(repo):
    for n in range(35):  # more than Firestore's 30-value "in" limit, to exercise chunking
        await repo.start_session(f"a{n}", "u1")
        await repo.add_cue_log(f"a{n}", "THREAT")
    await repo.add_alert("u1", "a0", "Possible scam call.", ["THREAT"])
    await repo.start_session("b0", "u2")
    await repo.add_cue_log("b0", "AUTHORITY_CLAIM")
    await repo.put_profile("u1", {"name": "A. Kumar"})
    await repo.add_trusted_contact("u1", {"name": "Priya", "phone": "+91-90000-00000", "relation": "daughter"})
    await repo.put_profile("u2", {"name": "B. Rao"})
    await repo.add_trusted_contact("u2", {"name": "Sam", "phone": "+91-91111-11111", "relation": "son"})

    assert await repo.counts("u1") == {"sessions": 35, "cue_logs": 35, "alerts": 1}
    assert await repo.delete_user_data("u1") == {
        "sessions": 35, "cue_logs": 35, "alerts": 1, "contacts": 1, "profile": 1,
    }
    assert await repo.counts("u1") == {"sessions": 0, "cue_logs": 0, "alerts": 0}
    assert await repo.counts("u2") == {"sessions": 1, "cue_logs": 1, "alerts": 0}
    assert await repo.get_profile("u1") == {} and await repo.list_trusted_contacts("u1") == []
    assert await repo.get_profile("u2") == {"name": "B. Rao"}, "another user's profile is untouched"
    assert [c["name"] for c in await repo.list_trusted_contacts("u2")] == ["Sam"]
    empty = {"sessions": 0, "cue_logs": 0, "alerts": 0, "contacts": 0, "profile": 0}
    assert await repo.delete_user_data("u1") == empty


async def test_ending_a_deleted_session_does_not_recreate_it(repo):
    await repo.start_session("s1", "u1")
    await repo.delete_user_data("u1")
    await repo.end_session("s1", 90, "intervened")
    assert await docs(repo, "sessions") == []


async def test_profile_and_contact_fields_are_cut_to_100_characters(repo):
    saved = await repo.put_profile("u1", {"name": "n" * 150, "phone": "", "city": "Pune"})
    assert saved == {"name": "n" * 100, "city": "Pune"}, "empty values are not stored"
    contact = await repo.add_trusted_contact("u1", {"name": "p" * 150, "phone": "1" * 150, "relation": "r" * 150})
    assert (len(contact["name"]), len(contact["phone"]), len(contact["relation"])) == (100, 100, 100)


async def test_a_contact_without_a_relation_is_stored_with_an_empty_one(repo):
    contact = await repo.add_trusted_contact("u1", {"name": "Priya", "phone": "+91-90000-00000"})
    assert contact["relation"] == ""
    assert [c["relation"] for c in await repo.list_trusted_contacts("u1")] == [""]


async def test_a_user_with_no_data_has_empty_everything(repo):
    assert await repo.session_cue_logs("nothing") == []
    assert await repo.counts("nobody") == {"sessions": 0, "cue_logs": 0, "alerts": 0}
    assert await repo.get_profile("nobody") == {} and await repo.list_trusted_contacts("nobody") == []


async def test_an_alert_keeps_its_signs_as_a_list_of_its_own(repo):
    signs = ["THREAT", "URGENCY"]
    alert_id = await repo.add_alert("u1", "s1", "Possible scam call.", signs)
    signs.append("LURE")
    assert (await repo.get_alert(alert_id))["cue_types"] == ["THREAT", "URGENCY"]


@pytest.mark.emulator
async def test_full_call_and_delete_everything_on_firestore(tmp_path):
    """A real uvicorn server in this test's event loop (the async Firestore client is bound to one loop)."""
    app = create_app(repo=emulator_repo(), fixtures_dir=tmp_path, auth_required=False)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    serving = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    base, ws_base = f"http://127.0.0.1:{port}", f"ws://127.0.0.1:{port}"
    try:
        session_id = uuid.uuid4().hex
        query = f"session_id={session_id}&backend=scripted&pace=0&realtime=false"
        kinds = []
        async with websockets.connect(f"{ws_base}/ws/ui/{session_id}") as ui:
            async with websockets.connect(f"{ws_base}/ws/mock-call/scam_digital_arrest_cbi?{query}") as call:
                async for message in call:
                    if json.loads(message)["type"] == "done":
                        break
            async for message in ui:
                if isinstance(message, str):
                    kinds.append(json.loads(message)["type"])
        assert "intervention" in kinds and kinds[-1] == "closed"
        async with httpx.AsyncClient(base_url=base) as http:
            summary = (await http.get("/api/me/summary")).json()
            assert (summary["cue_count"], summary["alert_count"], summary["session_count"]) == (5, 1, 1)
            assert "threatened the user" in (await http.get(f"/api/report/{session_id}")).json()["report"]
            assert (await http.delete("/api/me/data")).json() == {
                "sessions": 1, "cue_logs": 5, "alerts": 1, "contacts": 0, "profile": 0,
            }
            assert (await http.get("/api/me/summary")).json()["cue_count"] == 0
    finally:
        server.should_exit = True
        await serving
