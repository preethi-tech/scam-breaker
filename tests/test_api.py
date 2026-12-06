"""HTTP and WebSocket behaviour of the API, scripted backend, in-memory repository. No cloud."""
import uuid

import pytest
from fastapi.testclient import TestClient

from server.bridge import WHISPER
from server.main import create_app
from server.mock_call_streamer import FRAME_TAGS
from server.repository import InMemoryRepository


@pytest.fixture
def client(tmp_path):
    # Hermetic: an empty fixtures folder (text mode) and auth off, whatever .env says.
    with TestClient(create_app(InMemoryRepository(), fixtures_dir=tmp_path, auth_required=False)) as c:
        yield c


def run_call(client: TestClient, scenario_id: str, **params) -> tuple[list[dict], list[bytes], str]:
    """Open the UI socket, run the mock call to the end, and return (events, audio frames, session id)."""
    session_id = uuid.uuid4().hex
    options = {"session_id": session_id, "backend": "scripted", "pace": 0, **params}
    query = "&".join(f"{k}={v}" for k, v in options.items())
    events: list[dict] = []
    frames: list[bytes] = []
    token = params.get("token")
    with client.websocket_connect(f"/ws/ui/{session_id}" + (f"?token={token}" if token else "")) as ui:
        with client.websocket_connect(f"/ws/mock-call/{scenario_id}?{query}") as call:
            while call.receive_json()["type"] != "done":
                pass
        while True:
            message = ui.receive()
            if message["type"] == "websocket.close":
                break
            if message.get("bytes") is not None:
                frames.append(message["bytes"])
            else:
                import json

                events.append(json.loads(message["text"]))
                if events[-1]["type"] == "closed":
                    break
    return events, frames, session_id


def types(events: list[dict]) -> list[str]:
    return [e["type"] for e in events]


def test_healthz_and_scenarios(client):
    assert client.get("/healthz").json()["status"] == "ok"
    scenarios = client.get("/api/scenarios").json()
    assert len(scenarios) == 45
    assert set(scenarios[0]) == {"id", "label", "language", "note", "turns"}


def test_digital_arrest_over_websocket(client):
    events, frames, session_id = run_call(client, "scam_digital_arrest_cbi")
    kinds = types(events)
    assert kinds[0] == "started" and kinds[-1] == "closed"
    assert "warning" in kinds and "intervention" in kinds and "alert" in kinds and "ended" in kinds
    assert kinds.index("warning") < kinds.index("intervention") < kinds.index("ended")
    risk = [e["score"] for e in events if e["type"] == "risk"]
    assert risk == sorted(risk) and risk[-1] == 90  # SCAM
    whisper = [f for f in frames if f[0] == FRAME_TAGS[WHISPER]]
    assert whisper and all(f[0] == FRAME_TAGS[WHISPER] for f in frames)
    closed = events[-1]
    assert closed["mock_caller_received"] == {}, "the mock caller must hear no model audio"
    assert events[kinds.index("ended")]["outcome"] == "intervened"


def test_genuine_call_never_speaks(client):
    events, frames, _ = run_call(client, "genuine_courier_otp")
    assert "intervention" not in types(events) and "alert" not in types(events)
    assert frames == []


def test_customs_parcel_warns_then_speaks(client):
    events, _, _ = run_call(client, "scam_customs_parcel")
    kinds = types(events)
    assert kinds.index("warning") < kinds.index("intervention")
    assert [e["score"] for e in events if e["type"] == "risk"][:2] == [25, 60]  # UNCLEAR, then LIKELY_SCAM


def test_script_lines_can_be_turned_off(client):
    shown, _, _ = run_call(client, "genuine_courier_otp")
    hidden, _, _ = run_call(client, "genuine_courier_otp", show_script=0)
    assert "script_line" in types(shown) and "script_line" not in types(hidden)


def test_summary_report_and_delete_everything(client):
    _, _, session_id = run_call(client, "scam_digital_arrest_cbi")
    summary = client.get("/api/me/summary").json()
    assert summary["audio_stored"] == "none" and summary["transcript_stored"] == "none"
    assert summary["cue_count"] == 5 and summary["alert_count"] == 1 and summary["session_count"] == 1
    report = client.get(f"/api/report/{session_id}").json()["report"]
    assert "1930" in report and "threatened the user" in report
    client.put("/api/me/profile", json={"name": "A. Kumar", "phone": "+91-98000-00000", "city": "Chennai"})
    client.post("/api/trusted-contacts", json={"name": "Priya", "phone": "+91-90000-00000", "relation": "daughter"})
    assert client.delete("/api/me/data").json() == {
        "sessions": 1, "cue_logs": 5, "alerts": 1, "contacts": 1, "profile": 1,
    }
    assert client.get("/api/me/profile").json() == {"name": "", "phone": "", "city": ""}
    assert client.get("/api/trusted-contacts").json() == []
    after = client.get("/api/me/summary").json()
    assert (after["cue_count"], after["alert_count"], after["session_count"]) == (0, 0, 0)


def test_profile_and_contacts_roundtrip_and_feed_the_alert(client):
    client.put("/api/me/profile", json={"name": "A. Kumar", "phone": "+91-98000-00000", "city": "Chennai"})
    assert client.get("/api/me/profile").json()["city"] == "Chennai"
    contact = {"name": "Priya", "phone": "+91-90000-00000", "relation": "daughter"}
    created = client.post("/api/trusted-contacts", json=contact)
    assert created.status_code == 201
    assert [c["name"] for c in client.get("/api/trusted-contacts").json()] == ["Priya"]
    events, _, session_id = run_call(client, "scam_rbi_escrow")
    [alert] = [e for e in events if e["type"] == "alert"]
    assert alert["contacts"] == [{"name": "Priya", "phone": "+91-90000-00000"}]
    stored = client.get(f"/api/alerts/{alert['alert_id']}").json()
    assert stored["summary"] == alert["summary"] and stored["cue_types"] == alert["cue_types"]
    assert "Name: A. Kumar" in client.get(f"/api/report/{session_id}").json()["report"]


def test_bank_receives_cue_types_only(client):
    _, _, session_id = run_call(client, "scam_digital_arrest_cbi")
    mine = [a for a in client.get("/mock-bank/alerts").json() if a["session_id"] == session_id]
    assert len(mine) == 1 and set(mine[0]) == {"id", "received_at", "session_id", "cue_types", "scenario"}
    assert mine[0]["scenario"] == "digital_arrest"  # an enum, like the cue types: no words from the call


def test_unknown_scenario_is_refused(client):
    with client.websocket_connect("/ws/mock-call/nope?backend=scripted") as ws:
        assert ws.receive_json()["type"] == "error"


def test_cors_allows_localhost_only(client):
    ok = client.get("/healthz", headers={"Origin": "http://localhost:5173"})
    bad = client.get("/healthz", headers={"Origin": "https://evil.example"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert "access-control-allow-origin" not in bad.headers


# ---- sign-in and ownership ----

TOKENS = {"tok-alice": "alice", "tok-bob": "bob"}


async def fake_verify(token: str) -> str:
    return TOKENS[token]


@pytest.fixture
def secure(tmp_path):
    app = create_app(fixtures_dir=tmp_path, auth_required=True, verify_token=fake_verify)
    with TestClient(app) as c:
        yield c


def as_user(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_rest_needs_a_valid_token(secure):
    assert secure.get("/api/me/summary").status_code == 401
    assert secure.get("/api/me/summary", headers=as_user("forged")).status_code == 401
    assert secure.get("/api/me/summary", headers=as_user("tok-alice")).status_code == 200
    assert secure.get("/healthz").status_code == 200 and secure.get("/api/scenarios").status_code == 200


def test_websockets_need_a_valid_token(secure):
    from starlette.websockets import WebSocketDisconnect

    for path in ("/ws/ui/s1", "/ws/mock-call/scam_customs_parcel?backend=scripted", "/ws/ui/s1?token=forged"):
        with pytest.raises(WebSocketDisconnect) as closed, secure.websocket_connect(path) as ws:
            ws.receive_json()
        assert closed.value.code == 4401


def test_users_cannot_see_or_delete_each_others_data(secure):
    _, _, session_id = run_call(secure, "scam_digital_arrest_cbi", token="tok-alice")
    alice, bob = as_user("tok-alice"), as_user("tok-bob")
    assert secure.get(f"/api/report/{session_id}", headers=bob).status_code == 404
    assert secure.get(f"/api/report/{session_id}", headers=alice).status_code == 200
    assert secure.get("/api/me/summary", headers=bob).json()["cue_count"] == 0
    assert secure.delete("/api/me/data", headers=bob).json() == {
        "sessions": 0, "cue_logs": 0, "alerts": 0, "contacts": 0, "profile": 0,
    }
    assert secure.get("/api/me/summary", headers=alice).json()["cue_count"] == 5


def test_a_user_cannot_attach_to_another_users_call(secure):
    from starlette.websockets import WebSocketDisconnect

    with secure.websocket_connect("/ws/ui/shared?token=tok-alice"):
        intruder = secure.websocket_connect("/ws/ui/shared?token=tok-bob")
        with pytest.raises(WebSocketDisconnect) as closed, intruder as ws:
            ws.receive_json()
        assert closed.value.code == 4401
