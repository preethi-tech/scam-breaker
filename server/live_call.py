"""A live two-device call: real voices from two browsers, the same routing as a phone bridge would use.

The protected user opens the app and gets a six-digit room code; the "caller" (a teammate playing the
scammer) joins with it from another device. Each side streams its microphone as 16 kHz PCM.
- Caller audio goes through `Bridge.caller_audio`: to the guardian and, unless on hold, to the user.
- User audio goes through `Bridge.user_audio`: to the caller, and (HEAR_USER) mixed into what the guardian hears.
- The whisper reaches only the user. The caller's screen learns only that the call is on hold.
Nothing is recorded: audio passes through in memory, as in a mock call.

Who is protected is decided on the protected user's phone, which holds the contacts: by default unknown numbers
are protected and saved contacts are not. The caller's number (typed on the caller's demo screen, standing in for
caller ID) is passed to that phone in memory, never stored or logged, and the phone answers protect or not. Until
it says protect, no caller audio reaches the guardian, and the user can switch protection on at any time.
"""
import asyncio
import contextlib
import json
import logging
import re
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
CALLER_ID_TIMEOUT = 3.0  # the caller's page sends its number first; without one the call is from an unknown number
CHOICE_TIMEOUT = 5.0  # the user's phone answers at once; if it does not, protect, as for an unknown number
PHONE_NUMBER = re.compile(r"\+?\d{6,15}")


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


def caller_number(text: str | None) -> str | None:
    """The caller ID from the caller's first message, {type: caller_id, number}, as +digits or digits; else None."""
    try:
        message = json.loads(text or "{}")
        number = message.get("number") if message.get("type") == "caller_id" else None
    except (ValueError, AttributeError):
        return None
    if not isinstance(number, str):
        return None
    number = re.sub(r"[\s\-().]", "", number)
    return number if PHONE_NUMBER.fullmatch(number) else None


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
    number: str | None = None,
) -> ActiveCall:
    """Starts the call with nobody listening, and tells the user's phone who is calling so it can choose.

    fixtures_dir supplies the recorded notice (and the scripted whisper used by offline tests).
    """
    scenario = {"id": "live", "language": language, "turns": []}
    call = await build_call(
        session_id, scenario, backend_name, user_id, repo, channel, caller_leg, fixtures_dir, listen=False
    )

    async def mirror(event: dict[str, Any]) -> None:
        if (shown := caller_view(event)) is not None:
            await caller_leg.event(shown)

    channel.listeners.append(mirror)
    await announce(call, "mic")
    await channel.event({"type": "incoming", "number": number})  # to the user's phone only: caller_view drops it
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


async def protect_when_chosen(call: ActiveCall, timeout: float = CHOICE_TIMEOUT) -> None:
    """Wait for the user's phone to choose. Not protected (a saved contact): say so, and wait for the user to ask
    for protection, which they can do at any time in the call. No answer at all: protect."""
    try:
        protect = await asyncio.wait_for(call.choices.get(), timeout)
    except TimeoutError:
        protect = True
    if not protect:
        await call.channel.event({"type": "protection", "state": "not_protected"})
        while not await call.choices.get():
            pass
    await start_protection(call)


async def start_protection(call: ActiveCall) -> bool:
    """Start the guardian and plug it into the bridge; from here on it hears the caller. Then play 'AI protection
    is on' to the protected user only: the caller must not hear it, so a scammer is not warned off."""
    if call.listening or call.finished:
        return call.listening
    try:
        await call.guardian.start()
    except Exception as exc:  # the class name only, as everywhere else
        log.error("guardian start failed session=%s error=%s", call.session_id, type(exc).__name__)
        await call.channel.event({"type": "protection", "state": "off"})
        return False
    call.bridge.guardian = call.guardian
    call.listening = True
    call.tools.outcome = "clear"
    log.info("protection on session=%s", call.session_id)
    await call.channel.event({"type": "protection", "state": "active"})
    await play_notice(call, to_caller=False)
    return True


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
        if call.listening and not protection_off and getattr(call.guardian, "failed", None):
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
