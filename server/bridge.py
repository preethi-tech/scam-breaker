"""Audio routing for one call.

Rules enforced here, by construction:
- The guardian hears the whole call: the caller and, with HEAR_USER (the default), the user too, mixed in time order
  into the one audio stream Gemini Live takes. Hearing the user tells a check ("let me video call you first") from
  compliance ("the OTP is..."). The user's side is never sent while ScamBreaker itself is playing to the user, so
  the guardian does not hear its own warning through the user's microphone.
- Model audio can reach only the user leg, and only while the audio gate is open. There is no
  method that writes model audio to the caller leg.
- During an intervention the call is on hold: caller audio is muted toward the user (and the user's
  toward the caller) until the user stops the intervention or hangs up.
- The "call them back first" nudge plays to the user only, without a hold and without opening the gate.
"""
import audioop
from array import array
from collections.abc import Awaitable, Callable
from typing import Protocol

from server import metrics
from server.config import settings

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
NUDGE = "nudge"  # 24 kHz recorded "call them back on their saved number first", user leg only
NUDGE_RATE_BYTES = 48_000  # bytes per second of 24 kHz 16-bit mono
ECHO_TAIL = 0.5  # seconds after ScamBreaker stops playing during which the user's microphone may still carry it


class Leg(Protocol):
    async def write(self, kind: str, pcm: bytes) -> None: ...


class CallerAudioSink(Protocol):
    async def send_caller_audio(self, pcm: bytes) -> None: ...


class Mixer:
    """Both sides of the call, summed into one 16 kHz stream for the guardian, in time order.

    A chunk from one side waits for the other side's audio of the same moment and the two are added. A side that has
    sent nothing for QUIET_SECONDS (muted, or a recording in which only one side talks at a time) is not waited for,
    so a lone speaker reaches the guardian at once.
    """

    QUIET_SECONDS = 0.15
    MAX_BUFFER = 32_000  # 1 s; a side this far ahead is sent alone rather than held

    def __init__(self, send: Callable[[bytes], Awaitable[None]], clock: Callable[[], float] | None = None) -> None:
        self._send = send
        self._clock = clock or (lambda: metrics.now())
        self._buffers = {CALLER_AUDIO: bytearray(), USER_AUDIO: bytearray()}
        self._last = {CALLER_AUDIO: float("-inf"), USER_AUDIO: float("-inf")}

    async def add(self, side: str, pcm: bytes) -> None:
        now = self._clock()
        self._last[side] = now
        other = USER_AUDIO if side == CALLER_AUDIO else CALLER_AUDIO
        mine, theirs = self._buffers[side], self._buffers[other]
        mine += pcm
        n = min(len(mine), len(theirs)) // 2 * 2
        if n:
            mixed = audioop.add(bytes(mine[:n]), bytes(theirs[:n]), 2)
            del mine[:n], theirs[:n]
            await self._send(mixed)
        if now - self._last[other] > self.QUIET_SECONDS or len(mine) > self.MAX_BUFFER:
            if mine:
                await self._send(bytes(mine))
                mine.clear()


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
    def __init__(self, session_id: str, caller_leg: Leg, user_leg: Leg, hear_user: bool | None = None) -> None:
        self.session_id = session_id
        self.hear_user = settings.hear_user if hear_user is None else hear_user
        self._mixer = Mixer(self._to_guardian)
        self._user_quiet_until = 0.0  # the user's mic is not sent to the guardian while ScamBreaker plays to them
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
            if self.hear_user:
                await self._mixer.add(CALLER_AUDIO, pcm)
            else:
                await self.guardian.send_caller_audio(pcm)
        if not self.on_hold:
            await self._user.write(CALLER_AUDIO, pcm)

    async def _to_guardian(self, pcm: bytes) -> None:
        if self.guardian is not None:
            await self.guardian.send_caller_audio(pcm)

    def _track_sentence(self, voiced: bool) -> None:
        """A sentence has ended once END_OF_SENTENCE_MS of unvoiced audio follows voiced audio. For timing only."""
        now = metrics.now()
        if voiced:
            self._last_voiced_at = now
        elif self._last_voiced_at is not None and now - self._last_voiced_at >= END_OF_SENTENCE_MS / 1000:
            self.sentence_end = self._last_voiced_at

    async def user_audio(self, pcm: bytes) -> None:
        """To the caller, and to the guardian with HEAR_USER. Neither during a hold: the user is hearing the warning,
        and their microphone may be carrying it."""
        if self.on_hold:
            return
        await self._caller.write(USER_AUDIO, pcm)
        if self.hear_user and self.guardian is not None and metrics.now() >= self._user_quiet_until:
            await self._mixer.add(USER_AUDIO, pcm)

    async def play_nudge(self, pcm: bytes) -> None:
        """'Call them back on their saved number first', to the user only. No hold, gate untouched."""
        self._user_quiet_until = metrics.now() + len(pcm) / NUDGE_RATE_BYTES + ECHO_TAIL
        await self._user.write(NUDGE, pcm)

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
