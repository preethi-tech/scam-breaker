"""Global log redaction: no call content may reach a log line.

Installed as a LogRecord factory, so it applies to every logger and every handler, including ones
created later by libraries. Rules:
- Any argument whose text is longer than 40 characters is replaced with "<redacted>".
- Bytes are never logged, only their length.
- A record from a model-event logger (ADK, google-genai, websockets) whose message is longer than
  40 characters is replaced entirely. Those loggers are also raised to WARNING so payloads are not emitted.
Our own code logs only structured fields: session id, cue type, decision.

Our own loggers ("scambreaker.*") are also switched on at INFO with a stderr handler. Without that, Python's default
drops every INFO line, so none of the decisions or the per-call summary would reach Cloud Logging.
"""
import logging
from typing import Any

MAX_LEN = 40
REDACTED = "<redacted>"
MODEL_LOGGERS = ("google_adk", "google.adk", "google.genai", "google_genai", "websockets")
OUR_LOGGER = "scambreaker"

_installed = False


def _scrub(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, bytes | bytearray | memoryview):
        return f"<{len(value)} bytes>"
    return REDACTED if len(str(value)) > MAX_LEN else value


def redact(record: logging.LogRecord) -> logging.LogRecord:
    if record.name.startswith(MODEL_LOGGERS):
        try:
            message = record.getMessage()
        except Exception:  # a malformed record is dropped to a placeholder, never printed raw
            record.msg, record.args = f"{REDACTED} model event", None
            return record
        if len(message) > MAX_LEN:
            record.msg, record.args = f"{REDACTED} model event", None
            return record
    if isinstance(record.args, tuple):
        record.args = tuple(_scrub(a) for a in record.args)
    elif isinstance(record.args, dict):
        record.args = {k: _scrub(v) for k, v in record.args.items()}
    return record


def install() -> None:
    """Idempotent. Call once at process start, before any other logging setup."""
    global _installed
    if _installed:
        return
    previous = logging.getLogRecordFactory()

    def factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
        return redact(previous(*args, **kwargs))

    logging.setLogRecordFactory(factory)
    for name in MODEL_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    ours = logging.getLogger(OUR_LOGGER)
    ours.setLevel(logging.INFO)
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))
    ours.addHandler(handler)
    _installed = True
