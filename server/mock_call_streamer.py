"""Runs a scripted mock call: builds the call, plays the notice, then feeds the scenario turn by turn.

Audio mode: if tests/fixtures/<scenario_id>/<NN>_<speaker>.pcm exists (16 kHz, 16-bit, mono, made by
scripts/synthesize_scenarios.py), the caller's audio is streamed through the bridge, so it reaches the guardian
and the user, and the user's audio reaches the caller (and the guardian, with HEAR_USER). Text mode: if a fixture is missing, the caller's
line is sent to the guardian as text, so the demo still runs without fixtures.

The UI channel carries JSON events and binary audio frames: one tag byte, then 16-bit little-endian PCM.
"""
import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from server import metrics
from server.bridge import CALLER_AUDIO, NOTICE, NUDGE, USER_AUDIO, WHISPER, Bridge, Leg
from server.guardian_agent import INTERVENTION_LANGUAGE, GeminiLiveBackend, GuardianBackend, create_backend
from server.mock_bank_api import send_alert
from server.repository import Repository
from server.tools import SessionTools

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
FRAME_TAGS = {CALLER_AUDIO: 1, WHISPER: 2, NOTICE: 3, USER_AUDIO: 4, NUDGE: 5}  # first byte of every binary frame
CALLER_RATE = 16_000
CHUNK_BYTES = CALLER_RATE * 2 // 10  # 100 ms of 16 kHz 16-bit mono
TRAILING_SILENCE = b"\x00\x00" * CALLER_RATE  # 1 s, so the model's voice-activity detection ends the turn
NOTICE_TEXT = {
    "en": "AI scam protection is active for this call.",
    "hi": "इस कॉल पर एआई स्कैम सुरक्षा चालू है।",
}
LIVE_TEXT_TURN_TIMEOUT = 40.0
LIVE_QUIET_SECONDS = 4.0
LIVE_MAX_SETTLE = 45.0


def turn_fixture(fixtures_dir: Path, scenario_id: str, index: int, speaker: str) -> Path:
    return fixtures_dir / scenario_id / f"{index:02d}_{speaker}.pcm"


def read_fixture(path: Path) -> bytes | None:
    return path.read_bytes() if path.is_file() else None


class UiChannel:
    """Events and audio for one UI client. Buffers until the client connects, then drains in order.

    `listeners` also see every event; a live call uses one to tell the caller's screen about the hold.
    """

    def __init__(self) -> None:
        self.queue: asyncio.Queue[dict[str, Any] | bytes | None] = asyncio.Queue()
        self.listeners: list[Callable[[dict[str, Any]], Awaitable[None]]] = []

    async def event(self, event: dict[str, Any]) -> None:
        await self.queue.put(event)
        for listener in self.listeners:
            await listener(event)

    async def audio(self, kind: str, pcm: bytes) -> None:
        await self.queue.put(bytes([FRAME_TAGS[kind]]) + pcm)

    def close(self) -> None:
        self.queue.put_nowait(None)


class UiLeg:
    """The user's leg: whatever the user would hear is forwarded to the UI, except the kinds in `drop`.

    A single-device test drops CALLER_AUDIO: that audio came from this very device, so it is not sent back.
    """

    def __init__(self, channel: UiChannel, drop: frozenset[str] = frozenset()) -> None:
        self._channel = channel
        self._drop = drop

    async def write(self, kind: str, pcm: bytes) -> None:
        if kind not in self._drop:
            await self._channel.audio(kind, pcm)


class CountingLeg(Leg, Protocol):
    received: dict[str, int]  # bytes per audio kind, so the UI can show what reached the caller


class MockCallerLeg:
    """The scammer's leg in a mock call. Counts bytes so the UI can show that nothing private reaches it."""

    def __init__(self) -> None:
        self.received: dict[str, int] = {}

    async def write(self, kind: str, pcm: bytes) -> None:
        self.received[kind] = self.received.get(kind, 0) + len(pcm)


@dataclass
class ActiveCall:
    session_id: str
    scenario: dict[str, Any]
    backend_name: str
    channel: UiChannel
    bridge: Bridge
    tools: SessionTools
    guardian: GuardianBackend
    caller_leg: CountingLeg
    fixtures_dir: Path
    hangup_requested: asyncio.Event = field(default_factory=asyncio.Event)
    finished: bool = False
    listening: bool = True  # False until protection starts: no caller audio reaches the guardian before then
    choices: asyncio.Queue[bool] = field(default_factory=asyncio.Queue)  # the user's phone: protect this call?


def has_audio(fixtures_dir: Path, scenario: dict[str, Any]) -> bool:
    return turn_fixture(fixtures_dir, scenario["id"], 0, scenario["turns"][0]["speaker"]).is_file()


async def start_call(
    session_id: str,
    scenario: dict[str, Any],
    backend_name: str,
    user_id: str,
    repo: Repository,
    channel: UiChannel,
    fixtures_dir: Path = FIXTURES_DIR,
) -> ActiveCall:
    call = await build_call(session_id, scenario, backend_name, user_id, repo, channel, MockCallerLeg(), fixtures_dir)
    await announce(call, "audio" if has_audio(fixtures_dir, scenario) else "text")
    return call


async def build_call(
    session_id: str,
    scenario: dict[str, Any],
    backend_name: str,
    user_id: str,
    repo: Repository,
    channel: UiChannel,
    caller_leg: CountingLeg,
    fixtures_dir: Path,
    user_leg: UiLeg | None = None,
    listen: bool = True,
) -> ActiveCall:
    """Wire bridge, tools and guardian for one call, record the session and start the guardian.

    listen=False leaves the guardian unstarted and unplugged from the bridge, so the call runs without anyone
    listening until `start_protection` (in live_call) is called.
    """
    bridge = Bridge(session_id, caller_leg, user_leg or UiLeg(channel))
    tools = SessionTools(session_id, user_id, scenario["language"], repo, channel.event, bridge, send_alert)
    whisper = read_fixture(fixtures_dir / f"intervention_{INTERVENTION_LANGUAGE[scenario['language']]}.pcm")
    guardian = create_backend(
        backend_name,
        session_id=session_id,
        bridge=bridge,
        on_assess=tools.assess,
        scenario=scenario,
        whisper_pcm=whisper,
    )
    tools.intervene = guardian.send_intervene
    nudge = read_fixture(fixtures_dir / f"nudge_{INTERVENTION_LANGUAGE[scenario['language']]}.pcm")
    if nudge:
        async def play_nudge() -> bool:
            await bridge.play_nudge(nudge)
            return True

        tools.nudge = play_nudge
    await repo.start_session(session_id, user_id)
    if listen:
        bridge.guardian = guardian
        await guardian.start()
    else:
        tools.outcome = "not_protected"
    return ActiveCall(
        session_id, scenario, backend_name, channel, bridge, tools, guardian, caller_leg, fixtures_dir, listening=listen
    )


async def announce(call: ActiveCall, input_mode: str) -> None:
    """input_mode: audio (fixtures), text (injected lines), mic (a live two-device call), solo_mic (one phone's
    mic as the caller) or file (a recording decoded and streamed by the phone)."""
    await call.channel.event({
        "type": "started",
        "session_id": call.session_id,
        "scenario_id": call.scenario["id"],
        "backend": call.backend_name,
        "language": call.scenario["language"],
        "turns": len(call.scenario["turns"]),
        "input": input_mode,
    })


async def wait_for_assessments_to_settle(
    tools: SessionTools, quiet: float = LIVE_QUIET_SECONDS, limit: float = LIVE_MAX_SETTLE
) -> None:
    """Gemini's assessments can arrive after its turn ends: wait until none has arrived for `quiet` seconds."""
    waited = quiet_for = 0.0
    seen = tools.engine.latest
    while waited < limit and quiet_for < quiet:
        await asyncio.sleep(0.5)
        waited += 0.5
        now = tools.engine.latest
        quiet_for = 0.0 if now is not seen else quiet_for + 0.5
        seen = now


async def stream_pcm(send: Callable[[bytes], Awaitable[None]], pcm: bytes, realtime: bool) -> None:
    for i in range(0, len(pcm), CHUNK_BYTES):
        await send(pcm[i : i + CHUNK_BYTES])
        if realtime:
            await asyncio.sleep(0.1)


async def play_notice(call: ActiveCall, to_caller: bool = True) -> None:
    """'AI scam protection is active for this call', in English then Hindi. A live caller never hears it."""
    played = False
    for language in NOTICE_TEXT:
        pcm = read_fixture(call.fixtures_dir / f"notice_{language}.pcm")
        if pcm:
            await call.bridge.play_notice(pcm, to_caller)
            played = True
    await call.channel.event({"type": "notice", "text": NOTICE_TEXT["en"], "audio": played})


async def run_scenario(call: ActiveCall, pace: float = 1.0, show_script: bool = True, realtime: bool = True) -> None:
    """Feed every turn to the guardian: the caller's, and the user's too with HEAR_USER.

    With recordings, Gemini hears the call in real time and nothing waits for it, as on a live call; only at the
    end do we wait for its last reports. Injected text has no timing of its own, so each line waits for the
    model's turn instead.
    """
    await play_notice(call)
    turns = call.scenario["turns"]
    live = isinstance(call.guardian, GeminiLiveBackend)
    for index, turn in enumerate(turns):
        if call.hangup_requested.is_set():
            break
        await asyncio.sleep(pace)
        if show_script:  # synthetic test line from the scenario file, labelled as such in the UI
            await call.channel.event({"type": "script_line", "n": index + 1, "of": len(turns),
                                      "speaker": turn["speaker"], "text": turn["text"]})
        pcm = read_fixture(turn_fixture(call.fixtures_dir, call.scenario["id"], index, turn["speaker"]))
        if turn["speaker"] != "caller":
            if pcm:  # the guardian hears the user too (HEAR_USER); the silence lets it hear the turn end
                await stream_pcm(call.bridge.user_audio, pcm + TRAILING_SILENCE, realtime)
            if not live:
                await call.guardian.end_user_turn()  # the scripted backend reports a labelled user response
            continue
        if pcm:
            await stream_pcm(call.bridge.caller_audio, pcm + TRAILING_SILENCE, realtime)
        elif live:
            await call.guardian.send_caller_text(turn["text"])
            await call.guardian.wait_turn_complete(LIVE_TEXT_TURN_TIMEOUT)
            await wait_for_assessments_to_settle(call.tools)
        if not live:
            await call.guardian.end_caller_turn()  # the scripted backend reports this turn's labelled cues
    if live and not call.hangup_requested.is_set():
        await wait_for_assessments_to_settle(call.tools)  # the last sentence's assessment arrives after its audio ends


async def finish_call(call: ActiveCall) -> None:
    if call.finished:
        return
    call.finished = True
    await call.tools.hangup()
    metrics.clear(call.session_id)
    with contextlib.suppress(Exception):
        await call.guardian.close()
    await call.channel.event({"type": "closed", "mock_caller_received": call.caller_leg.received})
    call.channel.close()
