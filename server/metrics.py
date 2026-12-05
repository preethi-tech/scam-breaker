"""Per-stage timestamps for a later latency phase.

In memory only, never persisted. Every call to mark() can be deleted without changing behaviour.
Stages: audio_in, cue_received, decision, intervention_first_byte.
"""
import time
from collections import defaultdict

_marks: dict[str, list[tuple[str, float]]] = defaultdict(list)


def mark(session_id: str, stage: str) -> None:
    _marks[session_id].append((stage, time.monotonic()))


def marks(session_id: str) -> list[tuple[str, float]]:
    return list(_marks.get(session_id, []))
