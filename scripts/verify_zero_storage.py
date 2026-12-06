"""Proves that ScamBreaker keeps no call audio and no words from a call, anywhere.

Usage:
  python scripts/verify_zero_storage.py                    # scripted guardian, in-memory store: no cloud
  python scripts/verify_zero_storage.py --backend gemini   # the real Gemini Live guardian (uses credits)
  FIRESTORE_EMULATOR_HOST=localhost:8080 python scripts/verify_zero_storage.py --firestore-emulator
  python scripts/verify_zero_storage.py --plant-leak       # leaks on purpose, to show the check fails (exit 1)

How: every run makes fresh, random canaries that exist nowhere else: an English word and a Hindi word added to
every line of the calls, and a byte pattern written into every recording. Whole calls then go through the real
app, over its real websockets, as the phone uses it: three recorded calls (a scam in English, a scam in Hindi,
a genuine call), including the warning, the family alert, the bank alert and the 1930 report, and a live
two-device call. Then every place that could keep something is searched for any canary, in every form a leak
could take (plain text, JSON escapes, UTF-16, raw audio bytes, base64, hex):

  the database          every document in every collection (in memory, or the Firestore emulator)
  the bank's inbox      every alert the mock bank received
  the logs              every record from every logger, ours and Google's, at DEBUG level
  the temp folder       every file created or changed during the run
  the repository        every file, except .git, .venv and node_modules

Exits 0 if nothing is found, 1 if anything is, naming where (never what). Before scanning it checks that the
scanner does find a planted canary, so a pass cannot come from a scanner that sees nothing.
What it does not cover: the audio sent to Gemini (that is the service) and the audio played to the user (that is
the call); both are in transit, not stored.
"""
import argparse
import base64
import copy
import json
import logging
import os
import secrets
import shutil
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from server import logging_filter, mock_bank_api  # noqa: E402
from server.main import create_app  # noqa: E402
from server.mock_call_streamer import FIXTURES_DIR, turn_fixture  # noqa: E402
from server.repository import FirestoreRepository, InMemoryRepository  # noqa: E402
from server.scenarios import SCENARIOS  # noqa: E402

CALLS = ("scam_digital_arrest_cbi", "scam_kyc_otp_hi", "genuine_courier_otp")
SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", ".ruff_cache", ".pytest_cache"}
MAX_FILE_BYTES = 200 * 1024 * 1024
DEVANAGARI = [chr(c) for c in range(0x915, 0x939)]


class Canaries:
    """Fresh for every run, so a hit can only come from this run, never from this file or an earlier run."""

    def __init__(self) -> None:
        self.english = f"ZXQ-CANARY-{secrets.token_hex(6).upper()}"
        self.hindi = "".join(secrets.choice(DEVANAGARI) for _ in range(8))
        self.audio = secrets.token_bytes(96)  # 48 random 16-bit samples
        self.number = "9" + "".join(secrets.choice("0123456789") for _ in range(9))  # the live caller's caller ID

    def needles(self) -> dict[str, list[bytes]]:
        """Every form a canary could take if it leaked, by kind."""
        text: list[bytes] = []
        for word in (self.english, self.hindi):
            text += [word.encode(), word.encode("utf-16-le"), json.dumps(word).strip('"').encode()]
            text.append(json.dumps(word, ensure_ascii=False).strip('"').encode())
        text += [self.english.lower().encode()]
        middle = self.audio[24:72]
        audio = [middle, middle.hex().encode(), middle.hex().upper().encode()]
        for shift in range(3):  # base64 of a stream depends on where the canary falls in its 3-byte groups
            encoded = base64.b64encode(self.audio[shift:])
            audio.append(encoded[4:60])
        number = [self.number.encode(), self.number.encode("utf-16-le")]
        return {"text": list(dict.fromkeys(text)), "audio": audio, "number": number}


def found(needles: dict[str, list[bytes]], data: bytes) -> list[str]:
    return [kind for kind, forms in needles.items() if any(form in data for form in forms)]


# ---- the calls ----

def canary_scenarios(c: Canaries, fixtures: Path) -> list[dict[str, Any]]:
    """Copies of real labelled calls with the canaries in every line and every recording."""
    made = []
    for source_id in CALLS:
        scn = copy.deepcopy(next(s for s in SCENARIOS if s["id"] == source_id))
        scn["id"] = f"canary_{source_id}"
        for index, turn in enumerate(scn["turns"]):
            turn["text"] = f"{turn['text']} {c.english} {c.hindi}"
            original = turn_fixture(FIXTURES_DIR, source_id, index, turn["speaker"])
            pcm = original.read_bytes() if original.is_file() else bytes(32_000)
            half = len(pcm) // 4 * 2
            path = turn_fixture(fixtures, scn["id"], index, turn["speaker"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(pcm[:half] + c.audio + pcm[half:])
        made.append(scn)
    for name in ("notice_en.pcm", "notice_hi.pcm", "intervention_en.pcm", "intervention_hi.pcm"):
        if (FIXTURES_DIR / name).is_file():
            shutil.copy(FIXTURES_DIR / name, fixtures / name)
    return made


def receive_until_closed(ws: Any) -> int:
    count = 0
    while True:
        message = ws.receive()
        if message["type"] == "websocket.close":
            return count
        count += 1
        if message.get("text") and json.loads(message["text"]).get("type") == "closed":
            return count


def run_recorded_call(client: TestClient, scn: dict[str, Any], backend: str) -> int:
    session_id = secrets.token_hex(8)
    with client.websocket_connect(f"/ws/ui/{session_id}") as ui:
        realtime = "true" if backend == "gemini" else "false"
        url = f"/ws/mock-call/{scn['id']}?session_id={session_id}&backend={backend}&pace=0&realtime={realtime}"
        with client.websocket_connect(url) as call:
            while json.loads(call.receive_text())["type"] not in ("done", "error"):
                pass
        return receive_until_closed(ui)


def run_live_call(client: TestClient, c: Canaries, backend: str) -> int:
    """Two devices: the caller, with the canary number as caller ID, speaks with the canary in the audio; the user's
    phone chooses protection, the user answers, taps Not a scam, hangs up."""
    session_id = secrets.token_hex(8)
    caller_pcm = bytes(3200) + c.audio + bytes(3200)
    with client.websocket_connect(f"/ws/ui/{session_id}?live=1&backend={backend}&language=hi") as user:
        code = json.loads(user.receive_text())["code"]
        with client.websocket_connect(f"/ws/live-caller/{code}") as caller:
            caller.send_json({"type": "caller_id", "number": f"+91 {c.number}"})
            caller.receive_text()
            user.send_json({"type": "protect", "on": True})
            for _ in range(5):
                caller.send_bytes(caller_pcm)
                user.send_bytes(caller_pcm[::-1])
            user.send_json({"type": "not_a_scam"})
            user.send_json({"type": "warning_received", "device_ms": 80})
            caller.send_json({"type": "hangup"})
        return receive_until_closed(user)


# ---- the places to search ----

class Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.records: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(self.format(record))


def temp_files() -> dict[Path, tuple[float, int]]:
    seen: dict[Path, tuple[float, int]] = {}
    for path in walk(Path(tempfile.gettempdir()), skip=set()):
        try:
            stat = path.stat()
        except OSError:
            continue
        seen[path] = (stat.st_mtime, stat.st_size)
    return seen


def walk(root: Path, skip: set[str]) -> Iterator[Path]:
    try:
        entries = list(os.scandir(root))
    except OSError:
        return
    for entry in entries:
        try:
            if entry.is_dir(follow_symlinks=False):
                if entry.name not in skip:
                    yield from walk(Path(entry.path), skip)
            elif entry.is_file(follow_symlinks=False):
                yield Path(entry.path)
        except OSError:
            continue


def read(path: Path) -> bytes:
    try:
        return path.read_bytes() if path.stat().st_size <= MAX_FILE_BYTES else b""
    except OSError:
        return b""


async def firestore_documents(repo: FirestoreRepository) -> list[str]:
    docs = []
    async for collection in repo.db.collections():
        async for doc in collection.stream():
            docs.append(repr(doc.to_dict()))
    return docs


def plant_leak(c: Canaries) -> Path:
    """What a careless change would do: log the caller's words and number, and write their audio to a temp file."""
    logging.getLogger("scambreaker.careless").info("caller %s said %s", c.number, c.english)
    with tempfile.NamedTemporaryFile(prefix="sb-careless-", suffix=".pcm", delete=False) as f:
        f.write(bytes(100) + c.audio + bytes(100))
    return Path(f.name)


# ---- main ----

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--backend", choices=["scripted", "gemini"], default="scripted")
    parser.add_argument("--firestore-emulator", action="store_true", help="store in the Firestore emulator")
    parser.add_argument("--plant-leak", action="store_true", help="leak a canary on purpose: the check must fail")
    args = parser.parse_args()
    if args.firestore_emulator and not os.getenv("FIRESTORE_EMULATOR_HOST"):
        parser.error("--firestore-emulator needs FIRESTORE_EMULATOR_HOST; this script never writes to real Firestore")

    c = Canaries()
    needles = c.needles()
    planted = b"x" + needles["text"][0] + base64.b64encode(b"yz" + c.audio) + b"y" + c.number.encode()
    if found(needles, planted) != ["text", "audio", "number"]:
        print("FAIL: the scanner cannot find a planted canary, so it proves nothing")
        return 1

    logging_filter.install()
    capture = Capture()
    capture.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.addHandler(capture)
    root.setLevel(logging.DEBUG)

    inputs = Path(tempfile.mkdtemp(prefix="sb-canary-input-"))  # the canaries' own recordings: excluded
    before = temp_files()
    started = time.time()
    repo = FirestoreRepository() if args.firestore_emulator else InMemoryRepository()
    planted_file: Path | None = None
    scenarios = canary_scenarios(c, inputs)
    SCENARIOS.extend(scenarios)
    bank_before = len(mock_bank_api._alerts)
    try:
        app = create_app(repo, fixtures_dir=inputs, auth_required=False)
        with TestClient(app) as client:
            for scn in scenarios:
                events = run_recorded_call(client, scn, args.backend)
                print(f"call    {scn['id']:<40} {events} messages to the phone")
            print(f"call    {'live two-device call':<40} {run_live_call(client, c, 'scripted')} messages to the phone")
            if args.plant_leak:
                planted_file = plant_leak(c)
                print("planted a leak on purpose: the words in a log, the audio in a temp file")
            stored = (
                asyncio_run(firestore_documents(repo)) if isinstance(repo, FirestoreRepository)
                else [repr(doc) for docs in repo.collections().values() for doc in docs.values()]
            )
    finally:
        for scn in scenarios:
            SCENARIOS.remove(scn)
        root.removeHandler(capture)

    places: list[tuple[str, int, list[str]]] = []
    places.append(("database documents", len(stored), found(needles, "\n".join(stored).encode())))
    bank = repr(mock_bank_api._alerts[bank_before:])
    places.append(("bank alerts", len(mock_bank_api._alerts) - bank_before, found(needles, bank.encode())))
    logs = "\n".join(capture.records)
    places.append(("log records", len(capture.records), found(needles, logs.encode())))

    hits: list[str] = []
    changed = [
        p for p, (mtime, size) in temp_files().items()
        if before.get(p) != (mtime, size) and not p.is_relative_to(inputs) and mtime >= started - 1
    ]
    for path in changed:
        if kinds := found(needles, read(path)):
            hits.append(f"temp file {path} ({', '.join(kinds)})")
    places.append(("temp files created or changed", len(changed), ["see below"] if hits else []))

    repo_hits = []
    repo_files = list(walk(ROOT, SKIP_DIRS))
    for path in repo_files:
        if kinds := found(needles, read(path)):
            repo_hits.append(f"repository file {path.relative_to(ROOT)} ({', '.join(kinds)})")
    places.append(("repository files", len(repo_files), ["see below"] if repo_hits else []))
    shutil.rmtree(inputs, ignore_errors=True)
    if planted_file is not None:
        planted_file.unlink(missing_ok=True)

    forms = sum(map(len, needles.values()))
    print(f"\nscanner self-check: planted canaries found (words, audio and caller number, {forms} forms)")
    print(f"{'place':<32}{'searched':>10}  result")
    for name, count, kinds in places:
        print(f"{name:<32}{count:>10}  {'LEAK: ' + ', '.join(kinds) if kinds else 'clean'}")
    for line in hits + repo_hits:
        print("  " + line)
    leaked = any(kinds for _, _, kinds in places)
    kept = "\nPASS: no audio, no words and no caller number from the calls were kept"
    print("\nFAIL: a canary was found" if leaked else kept)
    return 1 if leaked else 0


def asyncio_run(coro: Any) -> Any:
    import asyncio

    return asyncio.run(coro)


if __name__ == "__main__":
    sys.exit(main())
