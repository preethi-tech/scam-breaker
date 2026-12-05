"""Check the cloud prerequisites: ADC, Firestore write/read/delete, and one Gemini Live turn.

Usage: python scripts/check_gcp.py
Writes one throwaway Firestore doc (deleted at once) and opens one short Live session.
"""
import asyncio
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import google.auth  # noqa: E402
from google import genai  # noqa: E402
from google.cloud import firestore  # noqa: E402
from google.genai import types  # noqa: E402

from server.config import settings  # noqa: E402


def check_adc() -> str:
    creds, adc_project = google.auth.default()
    project = settings.project or adc_project or ""
    if not project:
        raise RuntimeError("no project: set GOOGLE_CLOUD_PROJECT in .env")
    return f"ADC ok ({type(creds).__name__}), project={project}"


async def check_firestore() -> str:
    db = firestore.AsyncClient(project=settings.project or None)
    ref = db.collection("_healthcheck").document(uuid.uuid4().hex)
    await ref.set({"ok": True, "expireAt": datetime.now(UTC) + timedelta(hours=1)})
    snap = await ref.get()
    if not snap.exists:
        raise RuntimeError("write succeeded but read found nothing")
    await ref.delete()
    if (await ref.get()).exists:
        raise RuntimeError("delete did not remove the doc")
    return "Firestore write/read/delete ok"


async def check_live() -> str:
    client = genai.Client(vertexai=True, project=settings.project or None, location=settings.location)
    config = types.LiveConnectConfig(response_modalities=[types.Modality.AUDIO])
    audio_bytes = 0
    async with client.aio.live.connect(model=settings.live_model, config=config) as session:
        await session.send_client_content(
            turns=types.Content(role="user", parts=[types.Part(text="Reply with the single word OK.")]),
            turn_complete=True,
        )
        async for msg in session.receive():
            content = msg.server_content
            if content and content.model_turn:
                for part in content.model_turn.parts or []:
                    if part.inline_data and part.inline_data.data:
                        audio_bytes += len(part.inline_data.data)
            if content and content.turn_complete:
                break
    if not audio_bytes:
        raise RuntimeError("session opened but no audio came back")
    return f"Gemini Live ok, {audio_bytes} audio bytes"


async def main() -> int:
    print(f"project={settings.project or '(from ADC)'} location={settings.location} model={settings.live_model}")
    failed = False
    checks = [("adc", check_adc), ("firestore", check_firestore), ("live", check_live)]
    for name, fn in checks:
        try:
            result = fn()
            if asyncio.iscoroutine(result):
                result = await asyncio.wait_for(result, timeout=60)
            print(f"[PASS] {name}: {result}")
        except Exception as exc:  # report the exact blocker, keep going
            failed = True
            print(f"[FAIL] {name}: {type(exc).__name__}: {exc}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
