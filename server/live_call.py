"""A live two-device call: real voices from two browsers, the same routing as a phone bridge would use.

The protected user opens the app and gets a six-digit room code; the "caller" (a teammate playing the
scammer) joins with it from another device. Each side streams its microphone as 16 kHz PCM.
- Caller audio goes through `Bridge.caller_audio`: to the guardian and, unless on hold, to the user.
- User audio goes through `Bridge.user_audio`: to the caller only, never to the guardian.
- The whisper reaches only the user. The caller's screen learns only that the call is on hold.
Nothing is recorded: audio passes through in memory, as in a mock call.
"""
import asyncio
import contextlib
import logging
from pathlib import Path
from typing import Any

from server.bridge import CALLER_AUDIO
from server.mock_call_streamer import (
    FIXTURES_DIR,
    FRAME_TAGS,
    ActiveCall,
    MockCallerLeg,
    UiChannel,
    UiLeg,
    announce,
    build_call,
    play_notice,
)
from server.repository import Repository

log = logging.getLogger("scambreaker.live_call")

SOLO_SOURCES = {"mic": "solo_mic", "file": "file"}  # ?solo=... -> the "input" reported in the started event
LIVE_MAX_SECONDS = 600.0  # cost guard: Gemini Live bills by the minute, so a forgotten call ends itself
TICK_SECONDS = 1.0
RECONNECT_WAITS = (1.0, 2.0, 4.0)  # seconds before each attempt to reopen a dead guardian stream
READY_TIMEOUT = 8.0


class LiveCallerLeg:
    """The caller's browser: audio frames (tag byte + PCM) and a few status events, in order."""

    def __init__(self) -> None:
        self.received: dict[str, int] = {}
        self.queue: asyncio.Queue[dict[str, Any] | bytes | None] = asyncio.Queue()

    async def write(self, kind: str, pcm: bytes) -> None:
        self.received[kind] = self.received.get(kind, 0) + len(pcm)
        await self.queue.put(bytes([FRAME_TAGS[kind]]) + pcm)

    async def event(self, event: dict[str, Any]) -> None:
        await self.queue.put(event)

    def close(self) -> None:
        self.queue.put_nowait(None)


def caller_view(event: dict[str, Any]) -> dict[str, Any] | None:
    """What the caller's screen may know: hold, resume and end. Never risk, cues or alerts."""
    match event["type"]:
        case "intervention":
            return {"type": "hold"}
        case "risk" if event["cooldown"] and event["score"] == 0:
            return {"type": "resumed"}
        case "ended":
            return {"type": "ended"}
    return None


async def start_live_call(
    session_id: str,
    language: str,
    backend_name: str,
    user_id: str,
    repo: Repository,
    channel: UiChannel,
    caller_leg: LiveCallerLeg,
    fixtures_dir: Path = FIXTURES_DIR,
) -> ActiveCall:
    """fixtures_dir supplies the recorded notice (and the scripted whisper used by offline tests)."""
    scenario = {"id": "live", "language": language, "turns": []}
    call = await build_call(session_id, scenario, backend_name, user_id, repo, channel, caller_leg, fixtures_dir)

    async def mirror(event: dict[str, Any]) -> None:
        if (shown := caller_view(event)) is not None:
            await caller_leg.event(shown)

    channel.listeners.append(mirror)
    await announce(call, "mic")
    return call


async def start_solo_call(
    session_id: str,
    source: str,
    language: str,
    backend_name: str,
    user_id: str,
    repo: Repository,
    channel: UiChannel,
    fixtures_dir: Path = FIXTURES_DIR,
) -> ActiveCall:
    """One device is both ends: its audio (live mic, or a recording it decodes and streams) is the caller.

    The guardian hears it exactly as it hears a caller. Nothing is echoed back to the device, which still
    gets the notice and the whisper. There is no other person, so the caller leg is a byte counter.
    """
    scenario = {"id": source, "language": language, "turns": []}
    user_leg = UiLeg(channel, drop=frozenset({CALLER_AUDIO}))
    call = await build_call(
        session_id, scenario, backend_name, user_id, repo, channel, MockCallerLeg(), fixtures_dir, user_leg
    )
    await announce(call, SOLO_SOURCES[source])
    await play_notice(call)
    return call


async def notice_when_ready(call: ActiveCall, ready: asyncio.Event, timeout: float = READY_TIMEOUT) -> None:
    """Play 'AI protection is on' to the protected user only, once the caller has joined and their device is ready.

    The caller must not hear it: the protection is silent to them. The timeout covers a page that never reports ready.
    """
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(ready.wait(), timeout)
    await play_notice(call, to_caller=False)


async def watch_live_call(call: ActiveCall, max_seconds: float = LIVE_MAX_SECONDS) -> str:
    """Wait until either side hangs up or the cost cap is reached. If the guardian's stream dies, tell the user
    that protection is paused, and reconnect: protection must never be off without the user knowing."""
    waited = 0.0
    protection_off = False  # the call itself goes on: it is the users' call, not ours
    while waited < max_seconds:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(call.hangup_requested.wait(), TICK_SECONDS)
            return "hangup"
        waited += TICK_SECONDS
        if not protection_off and getattr(call.guardian, "failed", None):
            protection_off = not await reconnect(call)
    return "time_limit"


async def reconnect(call: ActiveCall, waits: tuple[float, ...] = RECONNECT_WAITS) -> bool:
    """Protection is paused while the guardian reconnects; tries a few times, then reports it off for this call."""
    failed = getattr(call.guardian, "failed", None)
    log.warning("guardian stream lost session=%s error=%s", call.session_id, failed)
    await call.channel.event({"type": "protection", "state": "paused"})
    restart = getattr(call.guardian, "restart", None)
    for wait in waits if restart else ():
        await asyncio.sleep(wait)
        if call.hangup_requested.is_set():
            return False
        if await restart():
            log.info("guardian reconnected session=%s", call.session_id)
            await call.channel.event({"type": "protection", "state": "active"})
            return True
    await call.channel.event({"type": "protection", "state": "off"})
    return False
