"""Audio routing for one call.

Rules enforced here, by construction:
- Only caller audio is sent to the guardian. The user's speech goes to the caller, never to the model.
- Model audio can reach only the user leg, and only while the audio gate is open. There is no
  method that writes model audio to the caller leg.
- During an intervention the call is on hold: caller audio is muted toward the user (and the user's
  toward the caller) until the user stops the intervention or hangs up.
"""
from typing import Protocol

from server import metrics

CALLER_AUDIO = "caller_audio"  # 16 kHz caller speech, played to the user
USER_AUDIO = "user_audio"  # 16 kHz user speech, played to the caller
WHISPER = "whisper"  # 24 kHz model audio, user leg only
NOTICE = "notice"  # "AI scam protection is active", played to both legs


class Leg(Protocol):
    async def write(self, kind: str, pcm: bytes) -> None: ...


class CallerAudioSink(Protocol):
    async def send_caller_audio(self, pcm: bytes) -> None: ...


class AudioGate:
    """Closed by default. Only an intervention opens it; model audio is dropped while it is closed."""

    def __init__(self) -> None:
        self.is_open = False
        self.dropped_chunks = 0

    def open(self) -> None:
        self.is_open = True

    def close(self) -> None:
        self.is_open = False


class Bridge:
    def __init__(self, session_id: str, caller_leg: Leg, user_leg: Leg) -> None:
        self.session_id = session_id
        self._caller = caller_leg
        self._user = user_leg
        self.gate = AudioGate()
        self.on_hold = False
        self.guardian: CallerAudioSink | None = None
        self._whisper_started = False

    async def play_notice(self, pcm: bytes) -> None:
        await self._caller.write(NOTICE, pcm)
        await self._user.write(NOTICE, pcm)

    async def caller_audio(self, pcm: bytes) -> None:
        metrics.mark(self.session_id, "audio_in")
        if self.guardian is not None:
            await self.guardian.send_caller_audio(pcm)
        if not self.on_hold:
            await self._user.write(CALLER_AUDIO, pcm)

    async def user_audio(self, pcm: bytes) -> None:
        if not self.on_hold:
            await self._caller.write(USER_AUDIO, pcm)

    def start_intervention(self) -> None:
        self.gate.open()
        self.on_hold = True
        self._whisper_started = False

    async def model_audio(self, pcm: bytes) -> None:
        if not self.gate.is_open:
            self.gate.dropped_chunks += 1
            return
        if not self._whisper_started:
            self._whisper_started = True
            metrics.mark(self.session_id, "intervention_first_byte")
        await self._user.write(WHISPER, pcm)

    def model_turn_complete(self) -> None:
        # Close only once the whisper has actually started, so a late turn_complete from an
        # earlier model turn cannot cut the intervention off before it begins.
        if self._whisper_started:
            self.gate.close()

    def end_intervention(self) -> None:
        self.gate.close()
        self.on_hold = False
