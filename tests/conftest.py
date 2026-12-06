"""Shared helpers for the deterministic (no-cloud) test suite."""
import json
import pathlib
from dataclasses import dataclass, field
from typing import Any

from server import logging_filter
from server.bridge import Bridge
from server.guardian_agent import ScriptedBackend
from server.repository import InMemoryRepository
from server.risk_engine import RiskEngine
from server.tools import SessionTools

logging_filter.install()

SCENARIOS: list[dict] = json.loads((pathlib.Path(__file__).parent / "scenarios.json").read_text(encoding="utf-8"))

CALLER_CHUNK = b"\x10\x00" * 160  # 10 ms of fake caller PCM
USER_CHUNK = b"\x20\x00" * 160  # 10 ms of fake user PCM, distinguishable from caller audio


class FakeClock:
    def __init__(self, t: float = 0.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def flatten_cues(scenario: dict) -> list[tuple[str, float]]:
    """All ground-truth cues of a dialogue, in turn order."""
    return [(c, conf) for turn in scenario["turns"] for c, conf in turn["cues"]]


def expected(scn: dict) -> str:
    """What the call should end in: speak (a full intervention), check (call them back first) or silent."""
    return scn.get("expect", "speak" if scn["label"] == "scam" else "silent")


def scenario(scenario_id: str) -> dict:
    return next(s for s in SCENARIOS if s["id"] == scenario_id)


class FakeLeg:
    """Records every write so tests can assert exactly what each leg heard."""

    def __init__(self) -> None:
        self.writes: list[tuple[str, bytes]] = []

    async def write(self, kind: str, pcm: bytes) -> None:
        self.writes.append((kind, pcm))

    def kinds(self) -> set[str]:
        return {k for k, _ in self.writes}

    def bytes_of(self, kind: str) -> int:
        return sum(len(p) for k, p in self.writes if k == kind)


@dataclass
class Call:
    bridge: Bridge
    tools: SessionTools
    backend: ScriptedBackend
    repo: InMemoryRepository
    caller_leg: FakeLeg
    user_leg: FakeLeg
    ui_events: list[dict[str, Any]] = field(default_factory=list)
    bank_posts: list[dict[str, Any]] = field(default_factory=list)
    intervene_calls: list[str] = field(default_factory=list)
    guardian_audio: list[bytes] = field(default_factory=list)

    def events(self, kind: str) -> list[dict[str, Any]]:
        return [e for e in self.ui_events if e["type"] == kind]


async def make_call(
    scn: dict,
    *,
    session_id: str = "s1",
    user_id: str = "u1",
    repo: InMemoryRepository | None = None,
    clock: FakeClock | None = None,
    hear_user: bool = False,
) -> Call:
    """hear_user defaults to off here: these tests are about decisions and routing, and the scripted guardian ignores
    audio. tests/test_both_sides.py covers the guardian hearing the user."""
    repo = repo or InMemoryRepository()
    caller_leg, user_leg = FakeLeg(), FakeLeg()
    bridge = Bridge(session_id, caller_leg, user_leg, hear_user=hear_user)
    call = Call(bridge, None, None, repo, caller_leg, user_leg)  # type: ignore[arg-type]

    async def ui(event: dict[str, Any]) -> None:
        call.ui_events.append(event)

    async def bank(payload: dict[str, Any]) -> None:
        call.bank_posts.append(payload)

    engine = RiskEngine(session_id, clock=clock) if clock else None
    tools = SessionTools(session_id, user_id, scn["language"], repo, ui, bridge, bank, engine)
    backend = ScriptedBackend(scn, bridge, tools.assess)

    async def intervene(language: str) -> None:
        call.intervene_calls.append(language)
        await backend.send_intervene(language)

    original_send = backend.send_caller_audio

    async def record_caller_audio(pcm: bytes) -> None:
        call.guardian_audio.append(pcm)
        await original_send(pcm)

    backend.send_caller_audio = record_caller_audio  # type: ignore[method-assign]
    tools.intervene = intervene
    bridge.guardian = backend
    call.tools, call.backend = tools, backend
    await repo.start_session(session_id, user_id)
    return call


async def play_turn(call: Call, turn: dict) -> None:
    if turn["speaker"] == "caller":
        await call.bridge.caller_audio(CALLER_CHUNK)
        await call.backend.end_caller_turn()
    else:
        await call.bridge.user_audio(USER_CHUNK)
        await call.backend.end_user_turn()


async def play(scn: dict, **kwargs: Any) -> Call:
    call = await make_call(scn, **kwargs)
    for turn in scn["turns"]:
        await play_turn(call, turn)
    return call
