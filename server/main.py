"""ScamBreaker API (FastAPI).

WebSockets (sign-in token as ?token=..., because browsers cannot set headers on a WebSocket)
  /ws/ui/{session_id}               events (JSON) and audio (binary: tag byte + PCM) to the app;
                                    receives {type: stop | not_a_scam | hangup}. With ?live=1 it also opens a
                                    live room (event {type: room, code}) and receives the user's mic as PCM;
                                    it gets {type: incoming, number} and answers {type: protect, on}.
                                    With ?solo=mic|file it starts a one-device test at once: the PCM it
                                    receives (live mic or a decoded recording) is treated as the caller.
  /ws/mock-call/{scenario_id}       starts a mock call and runs it to the end; query: session_id, backend,
                                    pace, show_script, realtime
  /ws/live-caller/{code}            the caller's device in a live two-device call: sends {type: caller_id, number}
                                    first (the demo's caller ID), then mic PCM and {type: hangup}; receives the
                                    user's voice and hold/resume/end
REST (Authorization: Bearer <Firebase ID token>)
  /healthz /api/scenarios /api/me/summary /api/me/profile /api/me/data /api/trusted-contacts /api/alerts/{id}
  /api/report/{session_id} /mock-bank/alerts

Auth: Firebase anonymous sign-in; the backend verifies the ID token with firebase-admin. AUTH_REQUIRED=false
(local runs) maps every request to one local user. Every session, alert and report is checked against its owner.
"""
import asyncio
import contextlib
import json
import logging
import secrets
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from server import logging_filter, metrics, mock_bank_api
from server.bridge import WHISPER
from server.config import settings
from server.guardian_agent import INTERVENTION_LANGUAGE, warm_up
from server.live_call import (
    CALLER_ID_TIMEOUT,
    SOLO_SOURCES,
    LiveCallerLeg,
    caller_number,
    protect_when_chosen,
    start_live_call,
    start_solo_call,
    watch_live_call,
)
from server.mock_call_streamer import (
    FIXTURES_DIR,
    FRAME_TAGS,
    ActiveCall,
    UiChannel,
    finish_call,
    run_scenario,
    start_call,
)
from server.report_agent import Narrator, narrate
from server.repository import Repository, create_repository
from server.scenarios import SCENARIOS, scenario_summary

logging_filter.install()
log = logging.getLogger("scambreaker.api")

LOCAL_USER = "local"
WS_UNAUTHORIZED = 4401
ALLOWED_ORIGINS = (
    r"https?://(localhost|127\.0\.0\.1)(:\d+)?"
    r"|https://hackathon-prototype-516715\.(web\.app|firebaseapp\.com)"
)

TokenVerifier = Callable[[str], Awaitable[str]]  # ID token -> uid; raises if invalid
BACKENDS = {"scripted", "gemini"}


def client_message(message: dict[str, Any]) -> tuple[bytes | None, str | None]:
    """A raw WebSocket message as (audio, control type). Malformed text is ignored, never echoed or logged."""
    if message.get("bytes"):
        return message["bytes"], None
    try:
        kind = json.loads(message.get("text") or "{}").get("type")
    except (ValueError, AttributeError):
        return None, None
    return None, kind if isinstance(kind, str) else None


WHISPER_TAG = bytes([FRAME_TAGS[WHISPER]])
MAX_DEVICE_DELAY_MS = 10_000


def device_delay_ms(message: dict[str, Any]) -> int | None:
    """The device's own delay from receiving the warning to playing it, from a warning_received message."""
    try:
        value = json.loads(message.get("text") or "{}").get("device_ms")
    except (ValueError, AttributeError):
        return None
    if isinstance(value, int | float) and not isinstance(value, bool) and 0 <= value <= MAX_DEVICE_DELAY_MS:
        return round(value)
    return None


def protect_choice(message: dict[str, Any]) -> bool:
    """The user's phone's answer in a {type: protect, on} message. Anything but an explicit false means protect."""
    try:
        return json.loads(message.get("text") or "{}").get("on") is not False
    except (ValueError, AttributeError):
        return True


async def verify_firebase_token(token: str) -> str:
    import firebase_admin
    from firebase_admin import auth

    try:
        firebase_admin.get_app()
    except ValueError:
        firebase_admin.initialize_app(options={"projectId": settings.project})
    claims = await asyncio.to_thread(auth.verify_id_token, token)
    return str(claims["uid"])


class Profile(BaseModel):
    name: str = ""
    phone: str = ""
    city: str = ""


class Contact(BaseModel):
    name: str
    phone: str
    relation: str = ""


def create_app(
    repo: Repository | None = None,
    fixtures_dir: Path = FIXTURES_DIR,
    auth_required: bool | None = None,
    verify_token: TokenVerifier = verify_firebase_token,
    warm_guardian: bool = False,
    narrator: Narrator | None = None,
) -> FastAPI:
    """warm_guardian: build the Gemini clients at startup so the first live call does not stall (production).
    narrator: the post-call report agent, asked only when the Report screen opens; None leaves the template report."""
    repo = repo or create_repository()
    require_auth = settings.auth_required if auth_required is None else auth_required
    channels: dict[str, tuple[UiChannel, str]] = {}  # session id -> (channel, owner uid)
    calls: dict[str, ActiveCall] = {}
    rooms: dict[str, tuple[str, str, str]] = {}  # live room code -> (session id, language, backend); one use

    def new_room_code() -> str:
        while (code := f"{secrets.randbelow(1_000_000):06d}") in rooms:
            pass
        return code

    async def uid_from_token(token: str | None) -> str:
        if not require_auth:
            return LOCAL_USER
        if not token:
            raise HTTPException(401, "sign-in required")
        try:
            return await verify_token(token)
        except Exception as exc:
            log.info("token rejected error=%s", type(exc).__name__)
            raise HTTPException(401, "invalid sign-in token") from exc

    async def current_user(authorization: Annotated[str | None, Header()] = None) -> str:
        token = authorization[7:].strip() if authorization and authorization.startswith("Bearer ") else None
        return await uid_from_token(token)

    User = Annotated[str, Depends(current_user)]

    async def ws_user(ws: WebSocket, token: str | None) -> str | None:
        """Accept the socket, then return the uid, or close it with 4401 if sign-in fails."""
        await ws.accept()
        try:
            return await uid_from_token(token)
        except HTTPException as exc:
            await ws.close(code=WS_UNAUTHORIZED, reason=str(exc.detail))
            return None

    def channel_for(session_id: str, uid: str) -> UiChannel | None:
        channel, owner = channels.setdefault(session_id, (UiChannel(), uid))
        return channel if owner == uid else None

    def owned_call(session_id: str, uid: str) -> ActiveCall:
        call = calls.get(session_id)
        if call is None or call.tools.user_id != uid:
            raise HTTPException(404, "session not found (it may have been deleted)")
        return call

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI):  # type: ignore[no-untyped-def]
        if warm_guardian:
            try:
                warm_up(settings.live_model)
            except Exception as exc:  # the app still serves mock calls without Gemini
                log.warning("guardian warm-up skipped error=%s", type(exc).__name__)
        yield

    app = FastAPI(title="ScamBreaker", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware, allow_origin_regex=ALLOWED_ORIGINS, allow_methods=["*"], allow_headers=["*"]
    )
    app.include_router(mock_bank_api.router)

    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        return {
            "status": "ok",
            "guardian_backend": settings.guardian_backend,
            "repository": type(repo).__name__,
            "auth_required": require_auth,
        }

    @app.get("/api/scenarios")
    async def scenarios() -> list[dict[str, Any]]:
        return [scenario_summary(s) for s in SCENARIOS]

    @app.get("/api/me/summary")
    async def summary(user: User) -> dict[str, Any]:
        counts = await repo.counts(user)
        return {
            "audio_stored": "none",
            "transcript_stored": "none",
            "cue_count": counts["cue_logs"],
            "alert_count": counts["alerts"],
            "session_count": counts["sessions"],
        }

    @app.get("/api/me/profile")
    async def get_profile(user: User) -> dict[str, str]:
        return {**Profile().model_dump(), **await repo.get_profile(user)}

    @app.put("/api/me/profile")
    async def put_profile(profile: Profile, user: User) -> dict[str, str]:
        return {**Profile().model_dump(), **await repo.put_profile(user, profile.model_dump())}

    @app.delete("/api/me/data")
    async def delete_everything(user: User) -> dict[str, int]:
        counts = await repo.delete_user_data(user)
        for session_id in [k for k, c in calls.items() if c.finished and c.tools.user_id == user]:
            del calls[session_id]
        return counts

    @app.get("/api/trusted-contacts")
    async def list_contacts(user: User) -> list[dict[str, Any]]:
        return await repo.list_trusted_contacts(user)

    @app.post("/api/trusted-contacts", status_code=201)
    async def add_contact(contact: Contact, user: User) -> dict[str, Any]:
        return await repo.add_trusted_contact(user, contact.model_dump())

    @app.get("/api/alerts/{alert_id}")
    async def get_alert(alert_id: str, user: User) -> dict[str, Any]:
        alert = await repo.get_alert(alert_id)
        if alert is None or alert["user_id"] != user:
            raise HTTPException(404, "alert not found")
        return {**alert, "created_at": alert["created_at"].isoformat(), "expireAt": alert["expireAt"].isoformat()}

    @app.get("/api/report/{session_id}")
    async def get_report(session_id: str, user: User) -> dict[str, str]:
        """The 1930 draft, and when the report agent is on, a summary in it and a message for family."""
        call = owned_call(session_id, user)
        narration = await narrator(*call.tools.labels(), call.tools.language) if narrator else None
        return {
            "session_id": session_id,
            "report": await call.tools.draft_report(narration.complaint_summary if narration else None),
            "family_message": narration.family_message if narration else "",
        }

    @app.websocket("/ws/ui/{session_id}")
    async def ws_ui(
        ws: WebSocket,
        session_id: str,
        token: str | None = None,
        live: bool = False,
        solo: str | None = None,
        language: str = "en",
        backend: str = "gemini",
    ) -> None:
        uid = await ws_user(ws, token)
        if uid is None:
            return
        channel = channel_for(session_id, uid)
        if channel is None:
            await ws.close(code=WS_UNAUTHORIZED, reason="not your session")
            return
        solo_call: ActiveCall | None = None
        if live or solo is not None:
            if (
                language not in INTERVENTION_LANGUAGE
                or backend not in BACKENDS
                or session_id in calls
                or (solo is not None and (live or solo not in SOLO_SOURCES))
            ):
                await ws.send_json({"type": "error", "message": "unknown language, backend or mode, or session in use"})
                await ws.close()
                channels.pop(session_id, None)
                return
        if solo is not None:
            try:
                solo_call = await start_solo_call(session_id, solo, language, backend, uid, repo, channel, fixtures_dir)
            except Exception as exc:  # the class name only, as everywhere else
                log.error("solo call start failed session=%s error=%s", session_id, type(exc).__name__)
                await ws.send_json({"type": "error", "message": f"the guardian could not start ({type(exc).__name__})"})
                await ws.close()
                channels.pop(session_id, None)
                return
            calls[session_id] = solo_call
        if live:
            code = new_room_code()
            rooms[code] = (session_id, language, backend)
            await ws.send_json({"type": "room", "code": code})

        async def pump() -> None:
            warning_sent = False
            while (item := await channel.queue.get()) is not None:
                if isinstance(item, bytes):
                    await ws.send_bytes(item)
                    if not warning_sent and item[:1] == WHISPER_TAG:
                        warning_sent = True
                        metrics.mark(session_id, "warning_sent")  # the first warning audio has left the server
                else:
                    await ws.send_json(item)
            await ws.close()

        async def listen() -> None:
            while (message := await ws.receive())["type"] != "websocket.disconnect":
                pcm, kind = client_message(message)
                call = calls.get(session_id)
                if call is None or call.finished or call.tools.user_id != uid:
                    continue
                if kind == "warning_received":  # the device got the first warning audio: timing only
                    metrics.mark(session_id, "warning_ack")
                    if (delay := device_delay_ms(message)) is not None:
                        metrics.note(session_id, "device_ms", delay)
                    continue
                if kind == "protect":
                    call.choices.put_nowait(protect_choice(message))
                    continue
                if pcm is not None and solo_call is not None:
                    await call.bridge.caller_audio(pcm)  # one-device test: this audio plays the caller
                elif pcm is not None:
                    await call.bridge.user_audio(pcm)  # to the caller; to the guardian too with HEAR_USER
                elif kind in ("stop", "not_a_scam"):
                    await call.tools.user_stop()
                elif kind == "hangup":
                    call.hangup_requested.set()

        sender = asyncio.create_task(pump())
        tasks = [sender, asyncio.create_task(listen())]
        if solo_call is not None:
            tasks.append(asyncio.create_task(watch_live_call(solo_call)))
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            if solo_call is not None:  # nobody else ends a one-device test
                await finish_call(solo_call)
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(asyncio.shield(sender), 2.0)  # deliver "ended" and "closed"
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            channels.pop(session_id, None)
            for code in [c for c, room in rooms.items() if room[0] == session_id]:
                del rooms[code]
            if (call := calls.get(session_id)) is not None and not call.finished:
                call.hangup_requested.set()  # the user left: end the call rather than leave it running

    @app.websocket("/ws/live-caller/{code}")
    async def ws_live_caller(ws: WebSocket, code: str, token: str | None = None) -> None:
        uid = await ws_user(ws, token)
        if uid is None:
            return
        room = rooms.pop(code, None)
        entry = channels.get(room[0]) if room else None
        if room is None or entry is None or room[0] in calls:
            await ws.send_json({"type": "error", "message": "no protected call is waiting with that code"})
            await ws.close()
            return
        session_id, language, backend = room
        channel, owner = entry
        number = None  # the caller ID, in memory only: passed to the user's phone, never stored or logged
        with contextlib.suppress(TimeoutError):
            first = await asyncio.wait_for(ws.receive(), CALLER_ID_TIMEOUT)
            if first["type"] == "websocket.disconnect":
                return
            number = caller_number(first.get("text"))
        leg = LiveCallerLeg()
        try:
            call = await start_live_call(
                session_id, language, backend, owner, repo, channel, leg, fixtures_dir, number
            )
        except Exception as exc:  # the class name only, as everywhere else
            log.error("live call start failed session=%s error=%s", session_id, type(exc).__name__)
            message = f"the guardian could not start ({type(exc).__name__})"
            await channel.event({"type": "error", "message": message})
            await ws.send_json({"type": "error", "message": message})
            await ws.close()
            return
        calls[session_id] = call
        await ws.send_json({"type": "connected", "language": language})

        async def pump() -> None:
            while (item := await leg.queue.get()) is not None:
                if isinstance(item, bytes):
                    await ws.send_bytes(item)
                else:
                    await ws.send_json(item)

        async def listen() -> None:
            while (message := await ws.receive())["type"] != "websocket.disconnect":
                pcm, kind = client_message(message)
                if pcm is not None:
                    await call.bridge.caller_audio(pcm)  # to the guardian if protected; to the user unless on hold
                elif kind == "hangup":
                    return

        sender = asyncio.create_task(pump())
        protection = asyncio.create_task(protect_when_chosen(call))
        enders = [asyncio.create_task(listen()), asyncio.create_task(watch_live_call(call))]
        try:
            done, _ = await asyncio.wait([sender, *enders], return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                if not task.cancelled() and (exc := task.exception()) is not None:
                    log.error("live call failed session=%s error=%s", session_id, type(exc).__name__)
        finally:
            await finish_call(call)
            leg.close()  # after finish_call, so the caller's screen still gets "ended"
            for task in [protection, *enders]:
                task.cancel()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(sender, 2.0)
            await asyncio.gather(protection, *enders, return_exceptions=True)
            with contextlib.suppress(Exception):
                await ws.close()

    @app.websocket("/ws/mock-call/{scenario_id}")
    async def ws_mock_call(
        ws: WebSocket,
        scenario_id: str,
        session_id: str | None = None,
        backend: str | None = None,
        pace: float = 1.0,
        show_script: bool = True,
        realtime: bool = True,
        token: str | None = None,
    ) -> None:
        uid = await ws_user(ws, token)
        if uid is None:
            return
        scenario = next((s for s in SCENARIOS if s["id"] == scenario_id), None)
        backend = backend or settings.guardian_backend
        session_id = session_id or uuid.uuid4().hex
        channel = channel_for(session_id, uid)
        if scenario is None or backend not in {"scripted", "gemini"} or session_id in calls or channel is None:
            await ws.send_json({"type": "error", "message": "unknown scenario or backend, or session not available"})
            await ws.close()
            return
        call = await start_call(session_id, scenario, backend, uid, repo, channel, fixtures_dir)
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


app = create_app(warm_guardian=True, narrator=narrate)
