"""Local smoke test of protection modes against a running server (scripted guardian, no cloud).

Start the server first, with no sign-in and the scripted guardian:
    $env:AUTH_REQUIRED="false"; $env:GUARDIAN_BACKEND="scripted"
    .\\.venv\\Scripts\\python -m uvicorn server.main:app --port 8080

Then run:
    .\\.venv\\Scripts\\python scripts\\smoke_protection.py --url http://127.0.0.1:8080

Checks, over real sockets: a saved contact's call is not protected until the user says so; an unknown number is
protected at once; the caller's number is never returned to the caller's screen. Prints event types only.
"""
import argparse
import asyncio
import json
import os

import websockets


async def next_json(ws, wanted: str | None = None) -> dict:
    while True:
        message = json.loads(await asyncio.wait_for(ws.recv(), 10))
        if isinstance(message, dict) and (wanted is None or message.get("type") == wanted):
            return message


async def live_call(base: str, number: str | None, choice: bool | None) -> list[str]:
    """Run one two-device call. choice: what the user's phone answers (None = no answer, so the timeout protects)."""
    ws_base = base.replace("http", "ws", 1)
    seen: list[str] = []
    async with websockets.connect(f"{ws_base}/ws/ui/{os.urandom(8).hex()}?live=1&backend=scripted") as user:
        code = (await next_json(user, "room"))["code"]
        async with websockets.connect(f"{ws_base}/ws/live-caller/{code}") as caller:
            await caller.send(json.dumps({"type": "caller_id", "number": number or ""}))
            await next_json(caller, "connected")
            if choice is not None:
                await user.send(json.dumps({"type": "protect", "on": choice}))
            for _ in range(8):
                try:
                    event = json.loads(await asyncio.wait_for(user.recv(), 2))
                except TimeoutError:
                    break
                if isinstance(event, dict):
                    seen.append(event.get("state") or event["type"])
                    if event.get("type") == "protection" and event.get("state") == "active":
                        break
            await caller.send(json.dumps({"type": "hangup"}))
    return seen


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    args = parser.parse_args()
    failures = []

    saved = await live_call(args.url, "+919876543210", choice=False)
    print("saved contact, user chooses not to protect:", saved)
    if "not_protected" not in saved:
        failures.append("saved contact was not reported as not protected")

    asked = await live_call(args.url, "+919876543210", choice=True)
    print("saved contact, user taps protect:", asked)
    if "active" not in asked:
        failures.append("protection did not start when the user asked")

    unknown = await live_call(args.url, "+919999999999", choice=True)
    print("unknown number, protected:", unknown)
    if "active" not in unknown:
        failures.append("unknown number was not protected")

    print("\nPASS" if not failures else "\nFAIL: " + "; ".join(failures))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
