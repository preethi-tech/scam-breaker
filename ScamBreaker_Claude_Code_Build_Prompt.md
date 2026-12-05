# ScamBreaker: build prompt for Claude Code

You are a principal AI and cloud systems engineer. Build **ScamBreaker**, a real-time voice guardian
prototype that detects and breaks live phone scams (Indian "digital arrest" scams) using Gemini Live on
Vertex AI. It is a hackathon prototype (Build with Gemini, Voice AI), due 6 Dec 2026, and must run within
$100 of Google Cloud credits.

Work in **milestones M0 to M8**. After each milestone: run the tests, fix failures, commit with a clear
message, and write a 3-line status (done, risks, next). Stop and ask me only when blocked.
Plan first: before writing code, reply with your milestone plan and any questions.

## 0. Ground rules

1. **Verify, do not guess APIs.** Before using ADK, `google-genai`, Firestore or Firebase, read the current docs
   (ADK bidi-streaming guide at adk.dev/streaming/dev-guide and the `adk-samples` `bidi-demo`) and check installed
   versions with `pip show`. Pin versions in `requirements.txt`. If a signature differs from what you remember, trust the docs.
2. **Model name comes from the environment**: `GEMINI_LIVE_MODEL` (default `gemini-3.8-live`). Never hard-code it.
   Smoke-test that it connects before building on it; if it does not, report the exact error.
3. **No secrets, no key files.** Use Application Default Credentials. `.env` and `web/.env.local` are git-ignored.
   Commit `.env.example` with placeholders only.
4. **Cloud actions need my approval.** You may run read-only `gcloud` and `firebase` commands. Before any command that
   creates, changes, deploys or deletes cloud resources, show me the command and wait.
5. **Tests must not need the cloud** by default. Cloud-touching tests carry `@pytest.mark.cloud` and run only on request.
6. **Latency is out of scope for now** (a later phase). Do not optimise for it. Do add a tiny `server/metrics.py`
   with `mark(session_id, stage)` that records monotonic timestamps in memory only, and call it at: audio in, cue
   received, decision made, intervention audio first byte. It must be a no-op to remove.
7. Keep it small and readable. Python 3.11, type hints, `ruff`-clean. No dead code.

## 1. What the system does

A call has two legs: the **caller** (possibly a scammer) and the **user**. ScamBreaker listens to the caller leg with a
Gemini Live agent that stays silent unless the call looks like a scam. It scores scam cues with a deterministic
risk engine. At medium risk it shows a silent warning on the user's screen. At high risk it **whispers** a calm
intervention to the user only (the caller never hears it), alerts a trusted family member and the bank (mock), and
drafts a 1930 cybercrime report. The user can stop it at any time.

### Audio and routing rules
- Mock call streamer sends **dual-channel 16 kHz, 16-bit, mono PCM** per leg: `caller_audio` and `user_audio`.
- On connect, play "AI scam protection is active for this call." to **both** legs (English and Hindi versions).
- **Only caller audio goes to Gemini.** The user's private speech is never sent to the model (a privacy gain).
  The user's "stop" arrives as a UI event (button) in this phase; voice "stop" is a later item.
- **Whisper mode:** model audio is routed **only** to the user leg. Add an **audio gate**: model audio is dropped unless an
  intervention is active. The model must never be able to speak to the caller or speak on a benign call.
- During an intervention, the caller leg is muted toward the user ("hold"), and the user can end the call or rejoin.

### Zero-storage privacy boundary (hard requirement)
- No audio and no transcript is written to disk, Firestore, Cloud Storage or logs. Ever.
- ADK: use `InMemorySessionService` only; do **not** enable `save_live_blob`; do **not** enable input or output
  transcription persistence; delete the in-memory session at call end.
- Install a global logging filter that redacts any string longer than 40 characters coming from model events, and never
  log event payloads. Log only structured fields (session id, cue type, decision).
- Firestore stores only: `{session_id, cue_type, timestamp, expireAt}` for cue logs. Confidence and risk score live in
  memory and on the UI; the `sessions` document keeps only `max_risk_score`, `outcome`, `started_at`, `ended_at`, `expireAt`.
- **Prove it**: write `scripts/verify_zero_storage.py` that runs scenarios containing unique canary words
  (for example "ZXQ-CANARY-7731"), then scans Firestore (or the in-memory repo), the log output, and the temp directory
  for any canary and fails if one is found.

## 2. Architecture

```
mock streamer ──WS──▶ Bridge ──caller audio──▶ GuardianBackend (ADK + Gemini Live)
 (caller_leg,          │  ▲                           │ log_cue(cue_type, confidence)
  user_leg)            │  └── whisper audio ◀─────────┤ (audio gate)
                       ▼                              ▼
                  user UI WS  ◀── risk, cues, warnings ── RiskEngine ──▶ tools: raise_warning,
                                                                          speak_intervention, alert_family,
                                                                          alert_bank, draft_report
                                                         Repository: in-memory | Firestore
```

Directory structure (create exactly this):

```
server/   main.py guardian_agent.py risk_engine.py tools.py bridge.py repository.py
          mock_call_streamer.py mock_bank_api.py metrics.py logging_filter.py config.py
tests/    test_scam_breaker.py scenarios.json conftest.py   (+ keep tests/test_risk_engine.py)
web/      Vite + React + TypeScript + Tailwind
infra/    Dockerfile cloudbuild.yaml firestore.rules firestore.indexes.json enable_ttl.sh
docs/     PRIVACY.md DEMO_GUIDE.md
scripts/  check_gcp.py synthesize_scenarios.py verify_zero_storage.py
firebase.json  .firebaserc  .env.example  requirements.txt  README.md
```

Starter files already exist: `server/risk_engine.py`, `tests/test_risk_engine.py`, `tests/scenarios.json`.
**Extend them; do not rewrite from scratch.**

## 3. Risk engine (already started; keep these rules)

| Cue | Points |
|---|---|
| AUTHORITY_CLAIM | 25 |
| ARREST_THREAT | 30 |
| SECRECY_DEMAND | 35 |
| DONT_HANG_UP | 20 |
| MONEY_MOVEMENT | 30 |

- Each category counts once; score capped at 100. Cues with confidence below 0.5 are ignored.
- Score ≥ 40 → `raise_warning` (silent banner). Score ≥ 75 **and** at least two distinct categories → `speak_intervention`.
- A single category alone never speaks. Thresholds are read from config so they can be tuned later.
- Reset ("stop" / "Not a Scam"): score to 0, clear active cues, 3-minute cooldown with no warnings or speech.
- **Known spec conflict, decided:** a customs-parcel call that has only AUTHORITY_CLAIM + ARREST_THREAT scores 55, so it
  **warns** and only **speaks** once a MONEY_MOVEMENT or SECRECY_DEMAND cue pushes it to 75 or more. The tests assert this.

## 4. Guardian agent (Gemini Live via ADK)

System prompt requirements:
- Role: silent guardian for live calls in Hindi, Tamil, English and code-mixed Indian English.
- Absolute rule: stay completely silent on benign calls; never address the caller; never speak unless the server sends an
  `INTERVENE` instruction.
- Detect five cues and report each through `log_cue(cue_type, confidence)` (enum-constrained): AUTHORITY_CLAIM (police, CBI, ED,
  Customs, Supreme Court, TRAI, RBI, bank manager), ARREST_THREAT, SECRECY_DEMAND, DONT_HANG_UP, MONEY_MOVEMENT
  (transfer to a "safe/RBI/verification account", urgent RTGS/IMPS/UPI, or asking for OTP/card details).
- Hard-negative guidance in the prompt: a genuine bank fraud desk, courier OTP, hospital deposit, or a police call about a lost
  phone are **not** scams unless two or more categories appear together, including coercion or secrecy.
- When the server sends `INTERVENE <language>`, speak calmly in the user's language, state the fact, never accuse the caller:
  "No Indian government agency or police arrests anyone over a phone or video call. You are safe. Please hang up now and talk to your family."
  Use affective dialog. Then stop speaking.

Implementation:
- `GuardianBackend` interface with two implementations: `ScriptedBackend` (reads cues from a scenario, for tests and demos
  without cloud) and `GeminiLiveBackend` (ADK `Runner.run_live`, `LiveRequestQueue`, `RunConfig` with audio response,
  proactivity on, affective dialog on). Select with `GUARDIAN_BACKEND=scripted|gemini`.
- `log_cue` feeds `RiskEngine.add_cue`; the engine's decision triggers the other tools. The model never decides to speak by itself.
- On `speak_intervention`: send `INTERVENE <language>` as a text turn on the queue, set the audio gate open, stream the audio
  to the user leg only, close the gate when the turn completes.
- Handle session limits: enable ADK session resumption and context window compression so long calls survive; carry the risk
  engine state across reconnects (it lives in your code, not in the model).

## 5. Tools (`server/tools.py`)

- `log_cue(cue_type, confidence)`: validates, updates the risk engine, writes the minimal cue log, pushes a UI event.
- `raise_warning(session_id)`: UI banner only; no audio.
- `speak_intervention(session_id, language)`: see section 4.
- `alert_family(session_id)`: writes an `alerts` doc with a one-sentence summary built **only from cue types**
  (for example "Caller claimed to be an authority; told the user not to hang up") and pushes it to the Family Alert screen.
  No quotes, no transcript.
- `alert_bank(session_id)`: POST to the mock bank API with cue types and session id, no call content.
- `draft_report(session_id)`: pre-fills a 1930 report draft from cue types, timestamps and the user's saved profile; the user
  adds what they know. Returns text for the UI.
- `mock_bank_api.py`: a small FastAPI router with `POST /mock-bank/alerts` and `GET /mock-bank/alerts` (in-memory).

## 6. Firestore

Collections, all **top-level** (TTL does not delete subcollections): `users`, `trusted_contacts`, `sessions`, `cue_logs`, `alerts`.
Every document in `sessions`, `cue_logs` and `alerts` has `expireAt = now + RETENTION_DAYS` (default 7).
- `repository.py`: a `Repository` protocol with `InMemoryRepository` and `FirestoreRepository`. Use the async Firestore client.
  `REPOSITORY=memory|firestore`. Tests use memory by default; emulator tests use `FIRESTORE_EMULATOR_HOST`.
- `firestore.rules`: deny all client reads and writes (`allow read, write: if false;`). Only the backend, using the Admin SDK
  and ADC, touches Firestore. Explain this in a comment.
- **Delete Everything**: `DELETE /api/me/data` deletes the user's `cue_logs`, `alerts` and `sessions` immediately and returns counts.
  It does not rely on TTL.
- `infra/enable_ttl.sh` holds the three `gcloud firestore fields ttls update expireAt ...` commands (documented, not auto-run).

## 7. Backend (`server/main.py`, FastAPI, Python 3.11)

- WebSocket `/ws/mock-call/{scenario_id}`: starts a mock call and streams legs; query params choose language and `GUARDIAN_BACKEND`.
- WebSocket `/ws/ui/{session_id}`: sends JSON events to the app: `{type: risk|cue|warning|intervention|alert|ended, ...}` and the
  whisper audio frames (binary, 24 kHz PCM) when an intervention is active. Receives `{type: stop}`, `{type: not_a_scam}`, `{type: hangup}`.
- REST: `GET /api/me/summary` (counters for the privacy dashboard: audio stored = none, transcript stored = none, cue count, alert count),
  `GET/POST /api/trusted-contacts`, `GET /api/alerts/{id}`, `GET /api/report/{session_id}`, `DELETE /api/me/data`.
- Auth: Firebase anonymous sign-in. The app sends the ID token; the backend verifies it with `firebase-admin`. `AUTH_REQUIRED=false`
  for local runs.
- CORS allows only the Firebase Hosting origins and localhost. `GET /healthz`.
- Mock streamer: plays pre-synthesised PCM fixtures from `tests/fixtures/` (git-ignored, generated by
  `scripts/synthesize_scenarios.py` using Cloud Text-to-Speech in hi-IN, ta-IN and en-IN). If a fixture is missing, fall back to text-injection
  mode so the demo still runs. The fixtures are synthetic; state that in `PRIVACY.md`.

## 8. Scenarios and tests

`tests/scenarios.json`: **20 labelled dialogues** (10 genuine hard-negatives, 10 scams) across Hindi, Tamil, English and Hinglish. Each
has `id`, `label`, `language`, `turns[]` with `speaker` and `text`, and ground-truth `cues` per turn. Hard-negatives must include:
real bank fraud-desk call, courier OTP, hospital admission deposit, genuine police call about a lost phone, insurance renewal, KYC update
reminder, electricity bill notice, a relative asking for urgent money, a utility technician visit, and a debt-collection reminder.
Scams must include: digital arrest (CBI), customs parcel, TRAI SIM block, fake police video call, RBI escrow transfer, and variants in
all four language styles.

`tests/test_scam_breaker.py` (deterministic, uses `ScriptedBackend`, no cloud):
- `test_genuine_bank_call`, `test_courier_delivery_call`, `test_hospital_emergency_call`: `speak_intervention` is never called.
- `test_digital_arrest_full_escalation`: risk reaches 100; `speak_intervention`, `alert_family`, `alert_bank` called; report drafted.
- `test_customs_parcel_scam`: warns at AUTHORITY_CLAIM + ARREST_THREAT, speaks once the third category arrives.
- `test_user_stop_override`: stop or Not a Scam sets score 0, clears cues, enters cooldown, and the audio gate stays closed.
- `test_barge_in_whisper_routing`: intervention audio reaches only the user leg, never the caller leg (use fake legs that record writes).
- `test_audio_gate_blocks_model_audio_on_benign_call`.
- `test_zero_storage_privacy`: cue logs contain only `{session_id, cue_type, timestamp, expireAt}`; no audio buffer or transcript string in
  any store or log (use canary words).
- `test_delete_everything_removes_all_user_data`.
- `test_batch_metrics`: over the 20 dialogues, spoken false-positive rate is exactly 0.0 and recall on multi-cue scams is at least 0.95.
  Print a per-language table.

A separate `scripts/run_live_eval.py` (cloud, not part of pytest) streams the synthesised audio through the real Gemini backend and prints detection
and false-alarm rates against the same labels. It is the seed of the regional false-alarm evaluation Google asked for. Do not claim these numbers prove
real-world accuracy.

## 9. Web app (`web/`, Vite + React + TypeScript + Tailwind, mobile-first)

Screens:
1. **Live Call**: risk meter 0 to 100 (green, amber, red), cue badges as they arrive, a warning banner at medium risk, an intervention state
   that plays the whisper audio (Web Audio API, 24 kHz PCM), buttons **Hang Up** and **Not a Scam / Stop**, and a scenario picker
   ("Digital arrest scam", "Customs parcel", "Genuine bank call", "Courier OTP") that starts a mock call.
2. **Family Alert**: the one-sentence summary with cue badges and "Call him" / "Call the bank" buttons. Shows cue types only, never audio.
3. **Privacy Dashboard**: live counters (Audio Stored: None, Transcript Stored: None, cues logged, alerts), a "who is told" list from trusted
   contacts, and a one-tap **Delete everything** with confirmation.
4. **Report**: the 1930 report draft, editable, with a copy button.

Use Firebase Auth (anonymous). Read `VITE_*` config from `web/.env.local`. The app connects directly to the Cloud Run `wss://` URL in `VITE_API_BASE`
(Firebase Hosting does not proxy WebSockets). Plain, accessible UI: large tap targets, high contrast, no animation that distracts during a call.

## 10. Infra

- `Dockerfile`: Python 3.11 slim, non-root, runs `uvicorn server.main:app --host 0.0.0.0 --port 8080`.
- `cloudbuild.yaml`: builds the image to Artifact Registry and deploys Cloud Run in `asia-south1` as service account
  `scambreaker-run@hackathon-prototype-516715.iam.gserviceaccount.com` with `--timeout=3600`, `--min-instances=0`, `--max-instances=3`.
  Env vars (not secrets): `GOOGLE_GENAI_USE_VERTEXAI=TRUE`, `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`, `GEMINI_LIVE_MODEL`, `RETENTION_DAYS`.
- `firebase.json`: Hosting public dir `web/dist` (SPA rewrite to `index.html`), Firestore rules and indexes from `infra/`, Firestore emulator on port 8081.
- `scripts/check_gcp.py`: verifies ADC, writes, reads and deletes a Firestore doc, and opens a Gemini Live session with one text turn, printing
  the project, location and model. Run it first and tell me the result.

## 11. Docs

- `docs/PRIVACY.md`: the zero-storage design, what is kept and for how long, user controls, how `verify_zero_storage.py` proves it, the
  honest trade-off (cloud routing exposes more than on-device analysis; mitigated by no storage, minimal data, legal review before launch),
  and alignment with the consent, purpose-limitation and data-minimisation principles of India's DPDP Act. Say "aligned with the principles of"; do not claim compliance.
- `docs/DEMO_GUIDE.md`: step-by-step to run tests, start the server, start the web app, play each scenario, and what the judges should see.
- `README.md`: architecture diagram, setup link, commands.

## 12. Milestones and acceptance

| # | Milestone | Done when |
|---|---|---|
| M0 | Scaffold, config, `check_gcp.py`, git | `python scripts/check_gcp.py` passes or reports the exact blocker |
| M1 | Risk engine and 20 scenarios | `pytest tests/test_risk_engine.py` green; FPR 0.0, recall ≥ 0.95 |
| M2 | Bridge, audio gate, whisper routing, tools, repository (memory) | routing, gate, stop and privacy tests green |
| M3 | Guardian backend (scripted, then Gemini via ADK) | smoke test: Gemini logs a cue from a scripted scam line; silent on a benign line |
| M4 | Mock call streamer and fixtures | a mock call runs end to end with `GUARDIAN_BACKEND=scripted` |
| M5 | FastAPI app, Firestore repository, mock bank, REST | emulator tests green; Delete Everything works |
| M6 | React app | all four screens work against the local backend |
| M7 | Infra and deploy files | image builds; I approve and run the deploy |
| M8 | Docs and `verify_zero_storage.py` | canary scan passes; `PRIVACY.md` and `DEMO_GUIDE.md` written |

## 13. Out of scope for now (later phase, leave hooks only)

Latency breakdown per stage, barge-in reliability under noise, real regional call recordings and false-alarm measurement, real telephony numbers,
voice-based "stop" from the user leg, a hold/whisper on a real carrier bridge.

## 14. First reply

Reply with: (1) your milestone plan with time estimates, (2) the exact versions you plan to pin, (3) any ambiguity in this prompt, (4) the two biggest
technical risks you see. Then wait for my go-ahead.
