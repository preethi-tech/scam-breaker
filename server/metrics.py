"""Per-stage timestamps, to show where a call's latency goes.

In memory only, never persisted, cleared when the call ends. Numbers only: never words or audio.

Stages, in the order they normally happen: audio_in, first_voice, cue_received, decision, then for the
assessment that made the rules speak: speak_sentence_end (the last voiced caller audio of the sentence it judged),
speak_assessment_in (Gemini's assessment reaches the server), speak_decision (the rules say speak), speak (the
gate opens), whisper_clip or intervention_first_byte (the first warning audio is handed to the user's leg),
warning_sent (that audio leaves the server on the user's socket), warning_ack (the user's device says it arrived).
Durations measured elsewhere are recorded with `note`: device_ms (the device's own delay from receiving the
warning to sound coming out), cue_log_save_ms (saving the cue log, done after the warning).
"""
import time
from collections import defaultdict

# perf_counter, not monotonic: on Windows monotonic ticks only every 15.6 ms, too coarse for these hops.
now = time.perf_counter

_marks: dict[str, list[tuple[str, float]]] = defaultdict(list)
_notes: dict[str, dict[str, int]] = defaultdict(dict)


def mark(session_id: str, stage: str) -> None:
    _marks[session_id].append((stage, now()))


def mark_at(session_id: str, stage: str, at: float) -> None:
    """Record a stage that happened earlier, at `at` (from `now()`)."""
    _marks[session_id].append((stage, at))


def note(session_id: str, name: str, ms: int) -> None:
    """Record a duration measured elsewhere. The first value for a name is kept."""
    _notes[session_id].setdefault(name, ms)


def call_seconds(session_id: str) -> int:
    """Whole seconds from the first audio the call received to now (0 if it never heard any)."""
    stamps = [at for stage, at in _marks.get(session_id, []) if stage == "audio_in"]
    return round(now() - stamps[0]) if stamps else 0


def marks(session_id: str) -> list[tuple[str, float]]:
    return list(_marks.get(session_id, []))


def clear(session_id: str) -> None:
    _marks.pop(session_id, None)
    _notes.pop(session_id, None)


HOPS = ("sentence_to_assessment_ms", "assessment_to_decision_ms", "decision_to_send_ms", "network_ms", "device_ms")


def latency(session_id: str) -> dict[str, int]:
    """Milliseconds, only for stages that happened.

    From the first moment the caller's voice was heard:
    first_cue_ms:  voice starts, then the first scam sign is kept as evidence
    speak_ms:      voice starts, then the rules decide to speak
    From the decision to speak:
    whisper_ms:    the first warning audio is handed to the user's leg
    voice_ms:      Gemini's own voice (only when a recorded warning played first)
    The hops from the end of the decisive sentence to the user hearing the warning (HOPS):
    sentence_to_assessment_ms  Gemini: end-of-speech detection (a fixed silence) plus the model's judgement
    assessment_to_decision_ms  the rules engine
    decision_to_send_ms        the server: gate, events, and the socket queue, until the warning leaves
    network_ms                 server to the user's device, half the measured round trip
    device_ms                  the device: scheduling plus audio output delay
    sentence_to_heard_ms       the sum, when every hop was measured
    Off the critical path:
    cue_log_save_ms            saving the cue log, after the warning has been sent
    """
    first: dict[str, float] = {}
    for stage, at in _marks.get(session_id, []):
        first.setdefault(stage, at)
    notes = _notes.get(session_id, {})

    def gap(start: str, end: str) -> int | None:
        if start in first and end in first and first[end] >= first[start]:
            return round((first[end] - first[start]) * 1000)
        return None

    clip = "whisper_clip" in first
    handed = "whisper_clip" if clip else "intervention_first_byte"
    round_trip = gap("warning_sent", "warning_ack")
    found: dict[str, int | None] = {
        "first_cue_ms": gap("first_voice", "cue_received"),
        "speak_ms": gap("first_voice", "speak"),
        "whisper_ms": gap("speak", handed),
        "voice_ms": gap("speak", "intervention_first_byte") if clip else None,
        "sentence_to_assessment_ms": gap("speak_sentence_end", "speak_assessment_in"),
        "assessment_to_decision_ms": gap("speak_assessment_in", "speak_decision"),
        "decision_to_send_ms": gap("speak_decision", "warning_sent" if "warning_sent" in first else handed),
        "network_ms": None if round_trip is None else round_trip // 2,
        "device_ms": notes.get("device_ms"),
        "cue_log_save_ms": notes.get("cue_log_save_ms"),
    }
    hops = [found[h] for h in HOPS]
    if all(h is not None for h in hops):
        found["sentence_to_heard_ms"] = sum(h for h in hops if h is not None)
    return {name: ms for name, ms in found.items() if ms is not None}
