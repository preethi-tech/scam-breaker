"""Per-stage timestamps, to show where a call's latency goes.

In memory only, never persisted, cleared when the call ends. Stages, in the order they normally happen:
audio_in, first_voice, cue_received, decision, speak, whisper_clip, intervention_first_byte.
"""
import time
from collections import defaultdict

_marks: dict[str, list[tuple[str, float]]] = defaultdict(list)


def mark(session_id: str, stage: str) -> None:
    _marks[session_id].append((stage, time.monotonic()))


def marks(session_id: str) -> list[tuple[str, float]]:
    return list(_marks.get(session_id, []))


def clear(session_id: str) -> None:
    _marks.pop(session_id, None)


def latency(session_id: str) -> dict[str, int]:
    """Milliseconds, only for stages that happened. Timed from the first moment the caller's voice was heard.

    first_cue_ms: voice starts, then the first scam cue is reported (sentence length plus Gemini's delay)
    speak_ms:     voice starts, then the rules decide to speak
    whisper_ms:   decision to the first whispered sound reaching the user
    voice_ms:     decision to Gemini's own voice (only when a recorded warning played first)
    """
    first: dict[str, float] = {}
    for stage, at in _marks.get(session_id, []):
        first.setdefault(stage, at)

    def gap(start: str, end: str) -> int | None:
        if start in first and end in first and first[end] >= first[start]:
            return round((first[end] - first[start]) * 1000)
        return None

    clip = "whisper_clip" in first
    found = {
        "first_cue_ms": gap("first_voice", "cue_received"),
        "speak_ms": gap("first_voice", "speak"),
        "whisper_ms": gap("speak", "whisper_clip" if clip else "intervention_first_byte"),
        "voice_ms": gap("speak", "intervention_first_byte") if clip else None,
    }
    return {name: ms for name, ms in found.items() if ms is not None}
