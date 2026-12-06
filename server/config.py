"""Runtime settings read from the environment (and `.env` locally). No secrets live here."""
import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes"}


@dataclass(frozen=True)
class Settings:
    project: str = field(default_factory=lambda: os.getenv("GOOGLE_CLOUD_PROJECT", ""))
    location: str = field(default_factory=lambda: os.getenv("GOOGLE_CLOUD_LOCATION", "asia-south1"))
    live_model: str = field(default_factory=lambda: os.getenv("GEMINI_LIVE_MODEL", "gemini-3.8-live"))
    # The post-call report agent (text only, never on the live call path).
    report_model: str = field(default_factory=lambda: os.getenv("GEMINI_REPORT_MODEL", "gemini-3.5-flash"))
    guardian_backend: str = field(default_factory=lambda: os.getenv("GUARDIAN_BACKEND", "scripted"))
    repository: str = field(default_factory=lambda: os.getenv("REPOSITORY", "memory"))
    retention_days: int = field(default_factory=lambda: int(os.getenv("RETENTION_DAYS", "7")))
    auth_required: bool = field(default_factory=lambda: _bool("AUTH_REQUIRED", False))
    # The guardian hears both sides of the call (mixed into one stream), not only the caller.
    hear_user: bool = field(default_factory=lambda: _bool("HEAR_USER", True))
    # Risk thresholds: tunable without code changes.
    medium_threshold: int = field(default_factory=lambda: int(os.getenv("RISK_MEDIUM_THRESHOLD", "40")))
    high_threshold: int = field(default_factory=lambda: int(os.getenv("RISK_HIGH_THRESHOLD", "75")))
    min_confidence: float = field(default_factory=lambda: float(os.getenv("RISK_MIN_CONFIDENCE", "0.5")))
    speak_confidence: float = field(default_factory=lambda: float(os.getenv("RISK_SPEAK_CONFIDENCE", "0.7")))
    cooldown_seconds: float = field(default_factory=lambda: float(os.getenv("RISK_COOLDOWN_SECONDS", "180")))


settings = Settings()
