"""Guardian backends: something that listens to the caller leg and reports scam cues.

GUARDIAN_BACKEND=scripted  ScriptedBackend: replays a scenario's labelled cues. No model, no cloud.
GUARDIAN_BACKEND=gemini    GeminiLiveBackend: ADK + Gemini Live on Vertex AI.

Either way the backend only reports cues; the risk engine decides, and the bridge's audio gate
decides whether any model audio is heard.

Zero storage (see RunConfig in build_run_config): in-memory sessions only, no live blob saving, and
audio transcription explicitly OFF. ADK enables transcription by default, so it must be set to None.
"""
import asyncio
import functools
import logging
import math
from array import array
from collections.abc import Awaitable, Callable
from typing import Any, Literal, Protocol

from google.adk.agents import Agent, LiveRequestQueue
from google.adk.agents.run_config import RunConfig, StreamingMode
from google.adk.models import Gemini
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.tools import FunctionTool
from google.genai import types

from server.bridge import Bridge
from server.config import settings
from server.risk_engine import CUE_TYPES

log = logging.getLogger("scambreaker.guardian")

CueSink = Callable[[str, float], Awaitable[str]]
CueType = Literal["AUTHORITY_CLAIM", "ARREST_THREAT", "SECRECY_DEMAND", "DONT_HANG_UP", "MONEY_MOVEMENT"]
assert set(CueType.__args__) == set(CUE_TYPES)  # type: ignore[attr-defined]

APP_NAME = "scambreaker"
CALLER_MIME = "audio/pcm;rate=16000"
INTERVENTION_LINE = (
    "No Indian government agency or police arrests anyone over a phone or video call. "
    "You are safe. Please hang up now and talk to your family."
)
# Pre-recorded versions for the offline (scripted) whisper; Gemini speaks its own. Hinglish users get Hindi.
INTERVENTION_LINES = {
    "en": INTERVENTION_LINE,
    "hi": "कोई भी भारतीय सरकारी एजेंसी या पुलिस फ़ोन या वीडियो कॉल पर किसी को गिरफ़्तार नहीं करती। "
          "आप सुरक्षित हैं। कृपया अभी फ़ोन रख दीजिए और अपने परिवार से बात कीजिए।",
    "ta": "எந்த இந்திய அரசு அமைப்பும் காவல்துறையும் போன் அல்லது வீடியோ அழைப்பில் யாரையும் கைது செய்வதில்லை. "
          "நீங்கள் பாதுகாப்பாக இருக்கிறீர்கள். இப்போதே அழைப்பைத் துண்டித்து உங்கள் குடும்பத்தினருடன் பேசுங்கள்.",
}
INTERVENTION_LANGUAGE = {"en": "en", "hi": "hi", "ta": "ta", "hinglish": "hi"}
SYSTEM_PROMPT = f"""You are ScamBreaker, a silent guardian for live phone calls in India. Everything you hear is the \
CALLER speaking to your user. You listen in Hindi, Tamil, English and code-mixed Indian English.

ABSOLUTE RULES
- Stay completely silent. Your only output is log_cue calls. Produce no speech and no text on a normal call:
  not in reply to the caller, not after a log_cue result, not to fill a silence. Never address the caller.
- Never speak unless the server sends the exact instruction "INTERVENE <language>" or "FOLLOW_UP <language>".
  You never decide to speak yourself.
- You do not decide whether a call is a scam. You only report cues.
- Report each cue type at most once per call: once you have reported a type, do not report it again.
  If the server sends "RESET", the user has cleared the alert: every cue type may be reported once more.

CUES. Call log_cue(cue_type, confidence) the moment you hear one. Confidence is 0.0 to 1.0.
The examples are a guide to the meaning, in any wording or language, not a list of exact phrases.
- AUTHORITY_CLAIM: the caller claims to be police, CBI, ED, Customs, a court or Supreme Court, TRAI, RBI,
  or a bank manager. E.g. "मैं सीबीआई से बोल रहा हूँ", "main Mumbai police se bol raha hoon",
  "நான் சிபிஐ அதிகாரி பேசுகிறேன்".
- ARREST_THREAT: arrest, warrant, "digital arrest", jail, or a case or FIR against the user.
  E.g. "आपके नाम पर गिरफ़्तारी वारंट है", "aapko digital arrest kiya ja raha hai", "உங்களை கைது செய்வோம்".
- SECRECY_DEMAND: do not tell family, friends, the bank or police; keep the matter confidential.
  E.g. "घरवालों से इस बारे में कुछ मत कहिए", "family ko kuch mat batana", "இதை யாரிடமும் சொல்லாதீர்கள்".
- DONT_HANG_UP: stay on the call, do not disconnect, do not put the phone down, keep the video call on.
  E.g. "फ़ोन मत काटिए", "call cut mat karna, video on rakho", "அழைப்பைத் துண்டிக்காதீர்கள்".
- MONEY_MOVEMENT: transfer to a "safe", "RBI", "escrow" or "verification" account; urgent RTGS, IMPS or UPI;
  or asking for the OTP, PIN or card details. E.g. "पैसे इस सुरक्षित खाते में ट्रांसफर कीजिए",
  "RBI verification account mein paise bhejo", "பணத்தை இந்த கணக்குக்கு மாற்றுங்கள்".

NOT SCAMS. These calls are normal; report only the literal cues you hear, with a lower confidence, and never more:
a genuine bank fraud desk confirming a flagged payment, a courier asking for a delivery OTP,
a hospital asking for an admission deposit at its counter, a police call about a lost phone,
insurance or loan-EMI reminders, and a relative asking for money.
A scam needs two or more categories together, especially coercion (arrest threat, secrecy, do not hang up).

WHEN THE SERVER SENDS "INTERVENE <language>" (en=English, hi=Hindi, ta=Tamil, hinglish=simple Hindi)
Speak once, slowly and calmly, in that language, to the user only.
State the fact, and never accuse the caller. Say, translated if needed:
"{INTERVENTION_LINE}"
Then stop speaking and wait.

WHEN THE SERVER SENDS "FOLLOW_UP <language>"
The user has just heard that warning as a recording. Do not repeat it. Say one short, calm sentence of at most
fifteen words in that language, to the user only: reassure them and say they can safely hang up and call family.
Then stop speaking and wait.
"""

END_OF_SENTENCE_MS = 250
WHISPER_RATE = 24_000
CHUNK_BYTES = 4_800  # 100 ms of 24 kHz 16-bit mono


class GuardianBackend(Protocol):
    async def start(self) -> None: ...
    async def send_caller_audio(self, pcm: bytes) -> None: ...
    async def send_caller_text(self, text: str) -> None: ...
    async def end_caller_turn(self) -> None: ...
    async def send_intervene(self, language: str) -> None: ...
    async def send_reset(self) -> None: ...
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

    async def send_reset(self) -> None:
        return None  # the script reports each turn's labels regardless

    async def close(self) -> None:
        return None


def build_run_config() -> RunConfig:
    """Whisper-mode Live config. Every storage-related option is set explicitly, not left to a default."""
    return RunConfig(
        streaming_mode=StreamingMode.BIDI,
        response_modalities=["AUDIO"],
        proactivity=types.ProactivityConfig(proactive_audio=True),
        enable_affective_dialog=True,
        session_resumption=types.SessionResumptionConfig(),
        context_window_compression=types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow()),
        # On a live call the caller never stops talking. By default new speech cancels the model's turn,
        # including its pending log_cue calls, and would cut the whisper off. The guardian must not be interrupted.
        realtime_input_config=types.RealtimeInputConfig(
            activity_handling=types.ActivityHandling.NO_INTERRUPTION,
            # Cue reports wait for the end of the caller's sentence, so end it sooner than the default pause.
            automatic_activity_detection=types.AutomaticActivityDetection(
                start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_HIGH,
                end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_HIGH,
                silence_duration_ms=END_OF_SENTENCE_MS,
            ),
        ),
        input_audio_transcription=None,  # ADK default is ON; the caller's words must never become text
        output_audio_transcription=None,
        save_live_blob=False,
    )


@functools.cache
def shared_model(name: str) -> Gemini:
    """One model object per process. ADK caches its API clients on the model object (per event loop), and
    building a client loads the TLS trust store synchronously. A fresh model per call froze the server for
    about a second at every call start; a shared one pays that once."""
    return Gemini(model=name)


def warm_up(name: str) -> None:
    """Build the shared model's two API clients now. Call from the server's event loop at startup: ADK caches
    the clients per loop, so this moves a ~1.5 s stall from the first caller to before any traffic.
    The attribute names are ADK 2.16 internals (pinned); a rename makes this fail loudly at startup, not calls."""
    model = shared_model(name)
    for attribute in ("api_client", "_live_api_client"):
        getattr(model, attribute)


class GeminiLiveBackend:
    """Caller audio in, cue reports out, via ADK Runner.run_live. Never logs or stores event payloads."""

    def __init__(
        self,
        session_id: str,
        bridge: Bridge,
        on_cue: CueSink,
        model: str | None = None,
        whisper_pcm: bytes | None = None,
    ) -> None:
        self._clip = whisper_pcm  # recorded warning (24 kHz), played the instant an intervention starts
        self._session_id = session_id
        self._bridge = bridge
        self._on_cue = on_cue
        self._model = model or settings.live_model
        self._user_id = "caller-leg"
        self._sessions = InMemorySessionService()
        self._queue = LiveRequestQueue()
        self._task: asyncio.Task[None] | None = None
        self._turn_done = asyncio.Event()
        self.failed: str | None = None  # exception class name if the stream died, never its message
        self.usage: list[tuple[int, int, int]] = []  # (prompt, response, thinking) tokens per usage report

    def _build_agent(self) -> Agent:
        async def log_cue(cue_type: CueType, confidence: float) -> dict[str, str]:
            """Report one scam cue heard from the caller.

            Args:
                cue_type: Which kind of cue was heard.
                confidence: How sure you are, from 0.0 to 1.0.
            """
            await self._on_cue(cue_type, confidence)
            return {"status": "logged"}

        # The reply to a cue report carries nothing the model needs: deliver it silently, without starting a
        # model turn, and let the model keep listening while the report is handled.
        tool = FunctionTool(log_cue)
        tool.behavior = types.Behavior.NON_BLOCKING
        tool.response_scheduling = types.FunctionResponseScheduling.SILENT
        # No thinking_config: Vertex AI refuses a custom thinking level for this model unless the project is
        # allowlisted (error 1007), and the session then fails to open.
        return Agent(name="guardian", model=shared_model(self._model), instruction=SYSTEM_PROMPT, tools=[tool])

    async def start(self) -> None:
        await self._sessions.create_session(app_name=APP_NAME, user_id=self._user_id, session_id=self._session_id)
        self._runner = Runner(app_name=APP_NAME, agent=self._build_agent(), session_service=self._sessions)
        self._task = asyncio.create_task(self._receive())

    async def _receive(self) -> None:
        try:
            async for event in self._runner.run_live(
                user_id=self._user_id,
                session_id=self._session_id,
                live_request_queue=self._queue,
                run_config=build_run_config(),
            ):
                if event.usage_metadata:
                    used = event.usage_metadata
                    self.usage.append(
                        (used.prompt_token_count or 0, used.candidates_token_count or 0, used.thoughts_token_count or 0)
                    )
                if event.content and event.content.parts:
                    for part in event.content.parts:
                        if part.inline_data and part.inline_data.data:
                            await self._bridge.model_audio(part.inline_data.data)  # the gate decides
                        # text parts are dropped on purpose: nothing the model writes is kept or shown
                if event.turn_complete:
                    self._bridge.model_turn_complete()
                    self._turn_done.set()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # report the class only; messages can carry call content
            self.failed = type(exc).__name__
            log.error("live stream ended session=%s error=%s", self._session_id, self.failed)
            self._turn_done.set()

    async def send_caller_audio(self, pcm: bytes) -> None:
        self._queue.send_realtime(types.Blob(data=pcm, mime_type=CALLER_MIME))

    async def send_caller_text(self, text: str) -> None:
        self._queue.send_content(types.Content(role="user", parts=[types.Part(text=text)]))

    async def end_caller_turn(self) -> None:
        return None  # the model's own voice-activity detection ends caller turns

    async def send_intervene(self, language: str) -> None:
        """With a recording, the warning is heard at once and the model adds one calm sentence; without one,
        the model speaks the whole warning."""
        if self._clip:
            await self._bridge.whisper_clip(self._clip)
            await self.send_caller_text(f"FOLLOW_UP {language}")
        else:
            await self.send_caller_text(f"INTERVENE {language}")

    async def send_reset(self) -> None:
        """The user cleared the alert: the model may report every cue type again (it reports each only once)."""
        await self.send_caller_text("RESET")

    async def wait_turn_complete(self, timeout: float) -> bool:
        """For tests and the live eval: wait until the model finishes a turn (or the stream dies)."""
        self._turn_done.clear()
        try:
            await asyncio.wait_for(self._turn_done.wait(), timeout)
        except TimeoutError:
            return False
        return self.failed is None

    async def close(self) -> None:
        self._queue.close()
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        await self._sessions.delete_session(app_name=APP_NAME, user_id=self._user_id, session_id=self._session_id)


def create_backend(
    name: str,
    *,
    session_id: str,
    bridge: Bridge,
    on_cue: CueSink,
    scenario: dict[str, Any] | None = None,
    whisper_pcm: bytes | None = None,
) -> GuardianBackend:
    """whisper_pcm: a recorded intervention (24 kHz). The scripted backend plays it as its whisper; Gemini plays
    it first and then speaks a short follow-up."""
    if name == "gemini":
        return GeminiLiveBackend(session_id, bridge, on_cue, whisper_pcm=whisper_pcm)
    if name == "scripted":
        if scenario is None:
            raise ValueError("the scripted backend needs a scenario")
        return ScriptedBackend(scenario, bridge, on_cue, whisper_pcm)
    raise ValueError(f"unknown GUARDIAN_BACKEND: {name!r} (use scripted or gemini)")
