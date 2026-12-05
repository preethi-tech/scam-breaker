"""ScamBreaker API. Local development build: in-memory repository, one anonymous local user, no auth yet.

WebSockets
  /ws/ui/{session_id}               events (JSON) and audio (binary: tag byte + PCM) to the app;
                                    receives {type: stop | not_a_scam | hangup}
  /ws/mock-call/{scenario_id}       starts a mock call and runs it to the end; query: session_id, backend,
                                    pace, show_script, realtime
REST: /healthz /api/scenarios /api/me/summary /api/me/profile /api/me/data /api/trusted-contacts /api/alerts/{id}
      /api/report/{session_id} /mock-bank/alerts
"""
import asyncio
import contextlib
import logging
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from server import logging_filter, mock_bank_api
from server.config import settings
from server.mock_call_streamer import (
    FIXTURES_DIR,
    ActiveCall,
    UiChannel,
    finish_call,
    run_scenario,
    start_call,
)
from server.repository import InMemoryRepository, Repository
from server.scenarios import SCENARIOS, scenario_summary

logging_filter.install()
log = logging.getLogger("scambreaker.api")

LOCAL_USER = "local"
ALLOWED_ORIGINS = (
    r"https?://(localhost|127\.0\.0\.1)(:\d+)?"
    r"|https://hackathon-prototype-516715\.(web\.app|firebaseapp\.com)"
)


class Profile(BaseModel):
    name: str = ""
    phone: str = ""
    city: str = ""


class Contact(BaseModel):
    name: str
    phone: str
    relation: str = ""


def create_app(repo: Repository | None = None, fixtures_dir: Path = FIXTURES_DIR) -> FastAPI:
    repo = repo or InMemoryRepository()
    channels: dict[str, UiChannel] = {}
    calls: dict[str, ActiveCall] = {}

    app = FastAPI(title="ScamBreaker")
    app.add_middleware(
        CORSMiddleware, allow_origin_regex=ALLOWED_ORIGINS, allow_methods=["*"], allow_headers=["*"]
    )
    app.include_router(mock_bank_api.router)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok", "guardian_backend": settings.guardian_backend, "repository": "memory"}

    @app.get("/api/scenarios")
    async def scenarios() -> list[dict[str, Any]]:
        return [scenario_summary(s) for s in SCENARIOS]

    @app.get("/api/me/summary")
    async def summary() -> dict[str, Any]:
        counts = await repo.counts(LOCAL_USER)
        return {
            "audio_stored": "none",
            "transcript_stored": "none",
            "cue_count": counts["cue_logs"],
            "alert_count": counts["alerts"],
            "session_count": counts["sessions"],
        }

    @app.get("/api/me/profile")
    async def get_profile() -> dict[str, str]:
        return {**Profile().model_dump(), **await repo.get_profile(LOCAL_USER)}

    @app.put("/api/me/profile")
    async def put_profile(profile: Profile) -> dict[str, str]:
        return {**Profile().model_dump(), **await repo.put_profile(LOCAL_USER, profile.model_dump())}

    @app.delete("/api/me/data")
    async def delete_everything() -> dict[str, int]:
        counts = await repo.delete_user_data(LOCAL_USER)
        for session_id in [k for k, c in calls.items() if c.finished]:
            del calls[session_id]
        return counts

    @app.get("/api/trusted-contacts")
    async def list_contacts() -> list[dict[str, Any]]:
        return await repo.list_trusted_contacts(LOCAL_USER)

    @app.post("/api/trusted-contacts", status_code=201)
    async def add_contact(contact: Contact) -> dict[str, Any]:
        return await repo.add_trusted_contact(LOCAL_USER, contact.model_dump())

    @app.get("/api/alerts/{alert_id}")
    async def get_alert(alert_id: str) -> dict[str, Any]:
        alert = await repo.get_alert(alert_id)
        if alert is None or alert["user_id"] != LOCAL_USER:
            raise HTTPException(404, "alert not found")
        return {**alert, "created_at": alert["created_at"].isoformat(), "expireAt": alert["expireAt"].isoformat()}

    @app.get("/api/report/{session_id}")
    async def get_report(session_id: str) -> dict[str, str]:
        call = calls.get(session_id)
        if call is None:
            raise HTTPException(404, "session not found (it may have been deleted)")
        return {"session_id": session_id, "report": await call.tools.draft_report()}

    @app.websocket("/ws/ui/{session_id}")
    async def ws_ui(ws: WebSocket, session_id: str) -> None:
        await ws.accept()
        channel = channels.setdefault(session_id, UiChannel())

        async def pump() -> None:
            while (item := await channel.queue.get()) is not None:
                if isinstance(item, bytes):
                    await ws.send_bytes(item)
                else:
                    await ws.send_json(item)
            await ws.close()

        async def listen() -> None:
            while True:
                message = await ws.receive_json()
                call = calls.get(session_id)
                if call is None or call.finished:
                    continue
                match message.get("type"):
                    case "stop" | "not_a_scam":
                        await call.tools.user_stop()
                    case "hangup":
                        call.hangup_requested.set()

        tasks = [asyncio.create_task(pump()), asyncio.create_task(listen())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            channels.pop(session_id, None)

    @app.websocket("/ws/mock-call/{scenario_id}")
    async def ws_mock_call(
        ws: WebSocket,
        scenario_id: str,
        session_id: str | None = None,
        backend: str | None = None,
        pace: float = 1.0,
        show_script: bool = True,
        realtime: bool = True,
    ) -> None:
        await ws.accept()
        scenario = next((s for s in SCENARIOS if s["id"] == scenario_id), None)
        backend = backend or settings.guardian_backend
        session_id = session_id or uuid.uuid4().hex
        if scenario is None or backend not in {"scripted", "gemini"} or session_id in calls:
            await ws.send_json({"type": "error", "message": "unknown scenario or backend, or session already exists"})
            await ws.close()
            return
        channel = channels.setdefault(session_id, UiChannel())
        call = await start_call(session_id, scenario, backend, LOCAL_USER, repo, channel, fixtures_dir)
        calls[session_id] = call
        await ws.send_json({"type": "started", "session_id": session_id})
        try:
            await run_scenario(call, pace=max(0.0, pace), show_script=show_script, realtime=realtime)
            await ws.send_json({"type": "done", "session_id": session_id})
        except WebSocketDisconnect:
            pass
        except Exception as exc:  # the class name only: messages can carry call content
            log.error("mock call failed session=%s error=%s", session_id, type(exc).__name__)
            await channel.event({"type": "error", "message": f"mock call failed: {type(exc).__name__}"})
        finally:
            await finish_call(call)
            with contextlib.suppress(Exception):
                await ws.close()

    return app


app = create_app()
