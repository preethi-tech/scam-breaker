"""Audio routing for one call.

Rules enforced here, by construction:
- Only caller audio is sent to the guardian. The user's speech goes to the caller, never to the model.
- Model audio can reach only the user leg, and only while the audio gate is open. There is no
  method that writes model audio to the caller leg.
- During an intervention the call is on hold: caller audio is muted toward the user (and the user's
  toward the caller) until the user stops the intervention or hangs up.
"""
from array import array
from typing import Protocol

from server import metrics

VOICE_LEVEL = 400  # mean absolute sample (of 32768) above which a chunk counts as speech, for timing only
# Silence that ends a caller's sentence. Gemini's end-of-speech detection is configured with the same value.
END_OF_SENTENCE_MS = 250


def is_voiced(pcm: bytes) -> bool:
    samples = array("h")
    samples.frombytes(pcm[: len(pcm) // 2 * 2])
    return bool(samples) and sum(map(abs, samples)) / len(samples) > VOICE_LEVEL


CALLER_AUDIO = "caller_audio"  # 16 kHz caller speech, played to the user
USER_AUDIO = "user_audio"  # 16 kHz user speech, played to the caller
WHISPER = "whisper"  # 24 kHz model audio, user leg only
NOTICE = "notice"  # "AI scam protection is active", played to the user (and to a mock caller leg)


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
        self._audio_seen = False
        self._voice_heard = False
        self._last_voiced_at: float | None = None
        self.sentence_end: float | None = None  # arrival of the last voiced chunk of the latest finished sentence

    async def play_notice(self, pcm: bytes, to_caller: bool = True) -> None:
        if to_caller:
            await self._caller.write(NOTICE, pcm)
        await self._user.write(NOTICE, pcm)

    async def caller_audio(self, pcm: bytes) -> None:
        if not self._audio_seen:
            self._audio_seen = True
            metrics.mark(self.session_id, "audio_in")
        voiced = is_voiced(pcm)
        if not self._voice_heard and voiced:
            self._voice_heard = True
            metrics.mark(self.session_id, "first_voice")
        self._track_sentence(voiced)
        if self.guardian is not None:
            await self.guardian.send_caller_audio(pcm)
        if not self.on_hold:
            await self._user.write(CALLER_AUDIO, pcm)

    def _track_sentence(self, voiced: bool) -> None:
        """A sentence has ended once END_OF_SENTENCE_MS of unvoiced audio follows voiced audio. For timing only."""
        now = metrics.now()
        if voiced:
            self._last_voiced_at = now
        elif self._last_voiced_at is not None and now - self._last_voiced_at >= END_OF_SENTENCE_MS / 1000:
            self.sentence_end = self._last_voiced_at

    async def user_audio(self, pcm: bytes) -> None:
        if not self.on_hold:
            await self._caller.write(USER_AUDIO, pcm)

    def start_intervention(self) -> None:
        self.gate.open()
        self.on_hold = True
        self._whisper_started = False

    async def whisper_clip(self, pcm: bytes) -> None:
        """A recorded warning for the user, sent the moment the intervention starts, before the model speaks.

        It is not the model's whisper: it does not start the model's turn, so a late turn_complete from an
        earlier model turn still cannot close the gate before the model's own words are heard.
        """
        if not self.gate.is_open:
            return
        metrics.mark(self.session_id, "whisper_clip")
        await self._user.write(WHISPER, pcm)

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
