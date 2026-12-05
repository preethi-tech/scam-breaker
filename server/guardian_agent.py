"""Guardian backends: something that listens to the caller leg and reports scam cues.

GUARDIAN_BACKEND=scripted  ScriptedBackend: replays a scenario's labelled cues. No model, no cloud.
GUARDIAN_BACKEND=gemini    GeminiLiveBackend (M3): ADK + Gemini Live on Vertex AI.

Either way the backend only reports cues; the risk engine decides, and the bridge's audio gate
decides whether any model audio is heard.
"""
import math
from array import array
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from server.bridge import Bridge

CueSink = Callable[[str, float], Awaitable[str]]

WHISPER_RATE = 24_000
CHUNK_BYTES = 4_800  # 100 ms of 24 kHz 16-bit mono


class GuardianBackend(Protocol):
    async def start(self) -> None: ...
    async def send_caller_audio(self, pcm: bytes) -> None: ...
    async def send_caller_text(self, text: str) -> None: ...
    async def end_caller_turn(self) -> None: ...
    async def send_intervene(self, language: str) -> None: ...
    async def close(self) -> None: ...


def chime(seconds: float = 0.6, freq: float = 660.0) -> bytes:
    """A soft tone standing in for the spoken whisper when no model or fixture is available."""
    n = int(WHISPER_RATE * seconds)
    fade = WHISPER_RATE // 20
    samples = array(
        "h",
        (int(6000 * min(1.0, i / fade, (n - i) / fade) * math.sin(2 * math.pi * freq * i / WHISPER_RATE))
         for i in range(n)),
    )
    return samples.tobytes()


class ScriptedBackend:
    """Replays a scenario's ground-truth cues, one caller turn at a time. Ignores audio and text."""

    def __init__(self, scenario: dict[str, Any], bridge: Bridge, on_cue: CueSink, whisper_pcm: bytes | None = None):
        self._turn_cues = [turn["cues"] for turn in scenario["turns"] if turn["speaker"] == "caller"]
        self._next_turn = 0
        self._bridge = bridge
        self._on_cue = on_cue
        self._whisper = whisper_pcm if whisper_pcm is not None else chime()

    async def start(self) -> None:
        return None

    async def send_caller_audio(self, pcm: bytes) -> None:
        return None  # cues come from the script, not from the audio

    async def send_caller_text(self, text: str) -> None:
        return None

    async def end_caller_turn(self) -> None:
        if self._next_turn >= len(self._turn_cues):
            return
        cues = self._turn_cues[self._next_turn]
        self._next_turn += 1
        for cue_type, confidence in cues:
            await self._on_cue(cue_type, confidence)

    async def send_intervene(self, language: str) -> None:
        for i in range(0, len(self._whisper), CHUNK_BYTES):
            await self._bridge.model_audio(self._whisper[i : i + CHUNK_BYTES])
        self._bridge.model_turn_complete()

    async def close(self) -> None:
        return None
