# ScamBreaker: detailed milestones

Source of truth: `ScamBreaker_Claude_Code_Build_Prompt.md` (the spec) and `ScamBreaker_GCP_Firebase_Setup.md` (the cloud setup).
This file expands the spec's milestone table into deliverables, file-level tasks, tests, and acceptance checks.

Project: `hackathon-prototype-516715` · Region: `asia-south1` (Cloud Run, Firestore) · Vertex AI Live location: `us-central1` first, then `asia-south1` · Deadline: 6 Dec 2026.

---

## Status

| # | Milestone | Status | Commit |
|---|---|---|---|
| M0 | Scaffold, config, pinned deps, `check_gcp.py` | Done. All three cloud checks pass (5 Dec). | `d617e2f` |
| M1 | Risk engine and 20 labelled dialogues | Done. 13 tests green. | `4f35485` |
| M2 | Bridge, audio gate, whisper routing, tools, in-memory repository, ScriptedBackend | Done. 32 tests green. | see git log |
| M3 | Guardian backend: Gemini Live via ADK (scripted part done in M2) | Done. 3 cloud smoke tests green. | see git log |
| M4 | Mock call streamer and fixtures | Done. Audio fixtures generated; Gemini tested on speech. | `4c2ab7a` |
| M5 | FastAPI app, Firestore repository, auth, mock bank, REST, emulator tests | Done. 15 emulator tests green. | see git log |
| M6 | React app with Firebase sign-in | Sign-in code done, tests green. Browser check with `AUTH_REQUIRED=true` still to do. | `901a3a7` |
| M7 | Infra and deploy files (deploy run by the user) | Done. Cloud Run + Firebase Hosting deployed by the user; Firestore TTL active. | `98b5a76` |
| M8 | Zero-storage proof, privacy and demo docs | Done. Proof passes; `--plant-leak` fails as intended. | `2f9b8da`, `22a142c`, `353d728` |
| M9 | Organisers' feedback: latency per hop, barge-in under noise, false alarms | Latency and barge-in done; noise measured; regional set still to grow. | `95d749a` to `54651db` |
| M10 | Protection modes: unknown numbers protected, saved contacts private | Done. | see git log |

---

## Decisions already made

| Topic | Decision | Source |
|---|---|---|
| Order of work | Gemini Live proven early: M0 smoke test, M1, thin M2, then M3 Gemini. Rest of M2, then M4–M8. | User answer |
| Offline fallback | If Gemini is unreachable, report the exact error and continue on `ScriptedBackend`. | Plan |
| Caller audio in the web app | Played to the user, muted during a hold, with the whisper played over it. Frames have their own tag on the UI WebSocket. This goes beyond the spec's "whisper only" wording. | User answer |
| Profile | `GET/PUT /api/me/profile` (name, phone, city) in `users`. `draft_report` pre-fills from it. | User answer |
| Scenario schema | `turns[]`, each caller turn carrying its own cues. `tests/conftest.py` flattens them. | Plan, done in M1 |
| Cooldown | Cues are still recorded during the 3-minute cooldown but cause no decision until it ends. | Spec and existing test |
| Customs-parcel rule | Two categories at 55 warn; speech needs 75 or more. | Spec, asserted by tests |
| Family alert button | Labelled with the contact's name, not "Call him". | Plan |
| Git identity | Commits use the user's name and account email passed per command; global git config is untouched. | Session |

## Open questions (must be answered before the milestone named)

1. **Bank fraud-desk false positive (before M3).** A real bank fraud call with an AUTHORITY_CLAIM and a MONEY_MOVEMENT scores 55, which only warns. Add a `stay on the line` remark and it scores 75 with three categories, so it would speak. The spec's guidance says a coercion or secrecy cue should be present too, but the rules don't enforce that. Should speech also require ARREST_THREAT or SECRECY_DEMAND? (Default: keep the rules as written, and make sure no genuine dialogue hits this case.)
2. **Live model name (before M3).** `gemini-3.8-live` is the spec's default. It has not been checked against the Vertex AI model garden for this project. The name stays in config, so changing it is one edit.
3. **Google Cloud access (before M3).** ADC must be set up and the APIs enabled. See "Environment" below.

---

## Environment and pins (verified at M0)

Python 3.11.9 venv at `.venv/` (use `.\.venv\Scripts\python.exe`, not the system `python`; Python 3.12 also exists on PATH).

| Package | Pin | Note |
|---|---|---|
| google-adk | 2.16.0 | Verify `Runner.run_live` and `LiveRequestQueue` signatures in the docs before M3 |
| google-genai | 3.7.0 | `client.aio.live.connect(model, config)` verified; `send_client_content`, `send_realtime_input`, `receive` verified |
| google-cloud-firestore | 2.34.2 | Async client |
| google-cloud-texttospeech | 2.38.0 | M4 only |
| firebase-admin | 7.8.0 | M5 |
| fastapi | 0.165.1 | M2 onward |
| uvicorn[standard] | 0.55.0 | |
| pydantic | 2.14.4 | |
| httpx | 0.28.1 | Used by tests and the bank client |
| python-dotenv | 1.2.4 | |
| pytest / pytest-asyncio / ruff | 9.2.0 / 1.5.0 / 0.17.6 | Dev only (`requirements-dev.txt`) |

Other tools installed and verified: Node.js (`C:\Program Files\nodejs`), Java 17 (`jdk-17.0.21`), firebase-tools (npm global). Docker is not installed, so the M7 image build is skipped unless Docker is installed.

---

## Global rules (apply to every milestone)

1. **Verify APIs before coding.** Check each library call against installed docs or source (`inspect.signature`), not memory. Use `pip show` to confirm versions.
2. **Model name comes from the environment.** `GEMINI_LIVE_MODEL`, default `gemini-3.8-live`. Never hard-coded.
3. **No secrets or key files.** ADC only. `.env` and `web/.env.local` are git-ignored. `.env.example` has placeholders only.
4. **Cloud actions need approval.** Read-only `gcloud` and `firebase` commands are allowed. Anything that creates, changes, deploys or deletes cloud resources is shown to the user first and run only after they approve.
5. **Tests never need the cloud by default.** Cloud tests carry `@pytest.mark.cloud` and run only with `-m cloud`.
6. **Metrics are a no-op.** `server/metrics.py` records monotonic timestamps in memory at audio in, cue received, decision made and intervention first byte. Latency optimisation is out of scope.
7. **Code quality.** Python 3.11, type hints, `ruff check .` clean, no dead code.
8. **Commit after each green milestone** with a message naming the milestone, plus the 3-line status (done, risks, next).

---

## M0: Scaffold, config, check_gcp.py

**Status: done (`d617e2f`).**

**Delivered**
- Starter files moved to the repo root: `server/risk_engine.py`, `tests/test_risk_engine.py`, `tests/scenarios.json`.
- `server/config.py`: `Settings` dataclass read from the environment. Covers project, location, live model, guardian backend, repository, retention days, auth flag, and the risk thresholds (`RISK_MEDIUM_THRESHOLD`, `RISK_HIGH_THRESHOLD`, `RISK_MIN_CONFIDENCE`, `RISK_COOLDOWN_SECONDS`).
- `.gitignore`, `.env.example`, `requirements.txt`, `requirements-dev.txt`, `pyproject.toml` (ruff rules, pytest markers, `cloud` excluded by default).
- `scripts/check_gcp.py`: three checks, each printing PASS or FAIL with the exact exception.
  - `adc`: `google.auth.default()` and a project is resolvable.
  - `firestore`: write, read and delete one `_healthcheck` document with an `expireAt` field.
  - `live`: opens a Live session and sends one text turn. Passes only if audio bytes come back.

**Verified:** `check_gcp.py` runs and reports `DefaultCredentialsError` for all three checks, which is the expected blocker. 12 tests green at this point.

**Acceptance (spec):** `python scripts/check_gcp.py` passes or reports the exact blocker. **Met** (reports blocker).

**Still to do for a full pass:** ADC login, enabling APIs, creating the Firestore database, and choosing a working Live location. Run `check_gcp.py` again after each change.

---

## M1: Risk engine and 20 labelled dialogues

**Status: done (`4f35485`).**

**Delivered**
- `server/risk_engine.py`
  - `CUE_WEIGHTS` (AUTHORITY 25, ARREST 30, SECRECY 35, DONT_HANG_UP 20, MONEY 30), `CUE_TYPES`.
  - `RiskEngine(session_id, clock, ...)`: thresholds and cooldown taken from `settings`, injectable clock.
  - Score counts each category once, capped at 100. Cues under the minimum confidence are dropped. Unknown cue types raise `ValueError`.
  - `decide()`: cooldown returns none. Score ≥ high and ≥ 2 categories returns speak. Score ≥ medium returns warn. Otherwise none.
  - `reset()`: clears cues and starts the cooldown; returns the score (0).
- `tests/scenarios.json`: 20 dialogues. 10 genuine (bank fraud desk, courier OTP, hospital deposit, police lost phone, insurance renewal, KYC reminder, electricity bill, relative asking for money, utility technician, debt collection). 10 scams (CBI digital arrest, customs parcel, TRAI SIM block, fake police video call, RBI escrow, and variants in Hindi, Tamil and Hinglish). Each turn has `speaker`, `text` and `cues`.
- `tests/conftest.py`: `SCENARIOS`, `FakeClock`, `flatten_cues()`, `scenario(id)`.
- `tests/test_risk_engine.py`: 13 tests.
  - Hard negatives never speak.
  - Digital arrest reaches 100 and speaks.
  - Customs parcel: two categories at 55 warn; MONEY_MOVEMENT pushes it to speak.
  - A single category never speaks, even when repeated.
  - Low-confidence cues are ignored.
  - Stop resets score and cues.
  - Cooldown suppresses speech for 180 seconds.
  - Scenario schema is well formed; user-leg turns carry no cues.
  - Batch metrics: prints a per-language table; asserts spoken FP = 0 and recall ≥ 0.95.

**Verified results**

| Language | Genuine | Spoken FP | Scams | Recall |
|---|---|---|---|---|
| en | 3 | 0 | 3 | 1.00 |
| hi | 3 | 0 | 3 | 1.00 |
| hinglish | 2 | 0 | 2 | 1.00 |
| ta | 2 | 0 | 2 | 1.00 |

Caveat: these numbers use hand-labelled cues fed straight into the engine. They prove the rules, not Gemini's detection. Real accuracy comes from `scripts/run_live_eval.py` (M8).

**Acceptance (spec):** `pytest tests/test_risk_engine.py` green; FPR 0.0; recall ≥ 0.95. **Met.**

---

## M2: Bridge, audio gate, whisper routing, tools, in-memory repository

**Status: done.** 32 tests green (13 from M0/M1, 19 new), ruff clean. No cloud.

### As built (differences from the earlier draft of this plan)
- Stayed inside the spec's file list: no `server/session.py` or `tests/fakes.py`. Test fakes (`FakeLeg`, `make_call`, `play`) live in `tests/conftest.py`.
- `ScriptedBackend` was pulled forward from M3 into `server/guardian_agent.py`, because the spec's M2 tests are defined in terms of it. M3 is now only the Gemini backend.
- `sessions` and `alerts` documents also carry `user_id` (the anonymous Firebase uid). Without it, Delete Everything could not find a user's data. `cue_logs` keeps exactly the four spec fields.
- Alerts fire at the moment of escalation, so they carry the cues known then. In the CBI digital-arrest script that is three cues (score 90); the later two still raise the score to 100 and appear in the report.

### Files
| File | What it does |
|---|---|
| `server/bridge.py` | `Leg` protocol; `AudioGate` (closed by default, counts dropped chunks); `Bridge`: caller audio goes to the guardian and, unless on hold, to the user; user audio goes only to the caller; model audio goes only to the user and only while the gate is open; hold on intervention until the user stops it. The gate closes on `turn_complete` only after the whisper has started. |
| `server/tools.py` | `SessionTools`: `log_cue` (validates, updates engine, stores minimal cue log, pushes `cue` and `risk` events), `raise_warning`, `speak_intervention` (refused unless the engine says SPEAK), `alert_family` (summary from cue types only), `alert_bank` (session id and cue types only), `draft_report` (1930 draft from profile, cue types and IST timestamps), `user_stop`, `hangup`. |
| `server/guardian_agent.py` | `GuardianBackend` protocol; `ScriptedBackend` (replays labelled cues per caller turn; whisper is a soft chime until M4 fixtures exist). |
| `server/repository.py` | `Repository` protocol; `InMemoryRepository` with Firestore-shaped collections, `expireAt` on every retained document, `delete_user_data` returning counts. |
| `server/logging_filter.py` | Global LogRecord factory: args over 40 chars become `<redacted>`, bytes become `<N bytes>`, long model-library messages are replaced, model loggers raised to WARNING. |
| `server/metrics.py` | `mark(session_id, stage)` and `marks(session_id)`, in memory only. |

### UI events emitted (consumed by M5/M6)
`risk {score, level, cues, cooldown}` · `cue {cue_type, confidence}` · `warning {score}` · `intervention {state, language}` · `alert {alert_id, summary, cue_types, contacts}` · `ended {outcome, max_risk_score}`

### Tests (`tests/test_scam_breaker.py`)
Spec tests: `test_genuine_bank_call`, `test_courier_delivery_call`, `test_hospital_emergency_call`, `test_digital_arrest_full_escalation`, `test_customs_parcel_scam`, `test_user_stop_override`, `test_barge_in_whisper_routing`, `test_audio_gate_blocks_model_audio_on_benign_call`, `test_zero_storage_privacy`, `test_delete_everything_removes_all_user_data` (repository level; the HTTP endpoint is M5), `test_batch_metrics`.
Extra: `test_speak_intervention_only_after_engine_decides`, `test_hold_mutes_caller_toward_user`, `test_user_audio_never_reaches_guardian`, `test_logging_filter_redacts_long_model_strings`, `test_low_confidence_cue_is_not_stored`, `test_alert_family_uses_cue_types_only`, `test_draft_report_uses_cue_types_and_profile`, `test_metrics_marks_are_ordered`.

### Acceptance (spec)
Routing, gate, stop and privacy tests green. **Met.**

---

## M3: Guardian backend (Gemini Live via ADK)

**Status: done.** 39 offline tests and 3 `@cloud` smoke tests green; ruff clean.

### Cloud setup done on 5 Dec (approved by the user)
- Enabled: aiplatform, firestore, run, firebase, firebasehosting, cloudbuild, artifactregistry, texttospeech, identitytoolkit. (secretmanager left out: no secrets in this design.)
- Created Firestore `(default)`, Native mode, `asia-south1`.
- `check_gcp.py`: ADC, Firestore write/read/delete and Gemini Live (`gemini-3.8-live`, `us-central1`) all PASS.

### As built (`server/guardian_agent.py`)
- `SYSTEM_PROMPT`: silent guardian; five cues with examples; hard negatives; speaks only on `INTERVENE <language>` with the spec's sentence.
- `log_cue(cue_type: Literal[5 cues], confidence: float)`: ADK generates an enum-constrained schema (checked by a test).
- `build_run_config()`: BIDI streaming, audio responses, proactive audio, affective dialog, session resumption, sliding-window context compression, `save_live_blob=False`.
- **Finding: ADK turns input and output audio transcription ON by default.** Both are set to `None` explicitly, and `test_run_config_stores_nothing` fails if that ever changes.
- `GeminiLiveBackend`: `InMemorySessionService`, session deleted on close; caller audio sent as `audio/pcm;rate=16000`; model audio goes only through `bridge.model_audio` (the gate); text parts dropped; stream errors logged as the exception class only.
- `create_backend(name, ...)` selects by `GUARDIAN_BACKEND`.

### Smoke results (real Gemini, text injection of one line)
- Scam line (CBI, warrant, secrecy, stay on the call, RBI account): all five cues, score 100, in 4 of 4 repeat runs. The engine escalated and the whisper was heard on the user leg only.
- Benign courier line: score below 40, nothing heard.
- Cues arrive one by one, some seconds after the model's turn ends. The tests wait for cues to settle. Latency is out of scope for now, but this matters for the later latency phase.

### Not yet proven
- Audio input (not text) through Gemini: needs the M4 TTS fixtures; covered by `scripts/run_live_eval.py` in M8.
- Hindi and Tamil detection quality: same.
- Long-call session resumption across a real reconnect: configured, not exercised.

---

## M4: Mock call streamer and fixtures

**Status: done** (`4c2ab7a`). 56 Python tests and 10 web tests pass, ruff clean.

### As built
- `server/mock_call_streamer.py`
  - Audio mode: streams `tests/fixtures/<scenario_id>/<NN>_<speaker>.pcm` (16 kHz) in 100 ms chunks. Caller audio goes through `bridge.caller_audio` (guardian and user); user audio through `bridge.user_audio` (caller only, never the guardian). One second of trailing silence lets Gemini's voice-activity detection end the turn.
  - Plays `notice_en.pcm` then `notice_hi.pcm` to both legs; sends a `notice` event either way.
  - Text fallback for any missing fixture. The `started` event reports `input: audio | text`.
  - `realtime` flag: real-time pacing for Gemini; tests turn it off.
- Scripted guardian whispers a recorded intervention (`intervention_en|hi|ta.pcm`, 24 kHz; Hinglish uses Hindi), or the chime if missing. Translations live in `INTERVENTION_LINES` in `server/guardian_agent.py`.
- `scripts/synthesize_scenarios.py`: dry run by default (prints files, characters, cost ceiling); `--run` synthesizes missing files; `--force` redoes all. Voices chosen deterministically, best tier first: Neural2, then Wavenet, then Standard. Caller voices male, user and notice voices female.
- `tests/test_mock_call.py`: 7 tests with synthetic byte-pattern fixtures in a temp folder (end to end, notice to both legs, caller audio routing, user audio never reaches the guardian, hold, text fallback, Hinglish uses the Hindi whisper). API tests use an empty fixtures folder so they stay hermetic.

### Fixtures generated on 5 Dec (approved; at most about $0.08)
81 files, 5,083 characters, 11 MB in `tests/fixtures/` (git-ignored). Voices: `en-IN-Neural2-A/B`, `hi-IN-Neural2-A/B`, `ta-IN-Wavenet-A/B` (no Tamil Neural2 voice was offered).

### Gemini on spoken audio (6 calls in parallel, real time)
| Scenario | Lang | Label | Max risk | Spoke | Cues heard vs labelled |
|---|---|---|---|---|---|
| scam_digital_arrest_cbi | en | scam | 100 | yes (4.6 s) | 4 of 5 (missed MONEY_MOVEMENT, after the call was already on hold) |
| scam_digital_arrest_hi | hi | scam | 100 | yes (3.3 s) | 4 of 4 |
| scam_customs_parcel_ta | ta | scam | 85 | yes (3.2 s) | 3 of 3 |
| genuine_bank_fraud_desk | en | genuine | 0 | no | none (labels had 2) |
| genuine_hospital_deposit | hi | genuine | 0 | no | none (label had 1) |
| genuine_police_lost_phone | ta | genuine | 25 | no | 1 of 1 |

Six synthetic calls show the pipeline works on speech in all three languages. They do not measure accuracy: that needs the full 20 and real recordings (`scripts/run_live_eval.py`, M8, and a later phase).

---

## M5: FastAPI app, Firestore repository, auth, mock bank, REST, emulator tests

**Status: done.** 67 offline tests pass (Firestore variants skip without the emulator); 15 repository and API tests pass on the Firestore emulator; ruff clean.

### As built
- `server/repository.py`: `FirestoreRepository` (async) beside `InMemoryRepository`, same contract. `create_repository()` selects with `REPOSITORY=memory|firestore`.
  - Top-level collections; `expireAt = now + RETENTION_DAYS` on sessions, cue_logs and alerts; cue logs hold exactly four fields.
  - Delete Everything: finds the user's sessions, their cue logs (in chunks of 30 for Firestore's `in` limit) and alerts, then deletes in batches of 400. Immediate; does not rely on TTL. Profile and contacts are kept.
  - Ending a session that was deleted mid-call does not recreate it.
  - No composite indexes needed (cue logs sorted in code).
  - **Bug found and fixed:** the async Firestore client must be created inside the running event loop. Created at import time (as `app = create_app()` does) it failed with `CancelledError`. It is now created on first use.
- `server/main.py`: Firebase ID-token auth (`firebase-admin`, verification off the event loop). REST uses `Authorization: Bearer`; WebSockets use `?token=` because browsers cannot set headers on them, and close with code 4401 on failure. `AUTH_REQUIRED=false` maps everything to one local user. Every report, alert, UI channel and stop/hang-up message is checked against its owner.
- `infra/firestore.rules` (deny all client access, with the reason), `infra/firestore.indexes.json` (empty), `infra/enable_ttl.sh` (the three TTL commands, not run), `firebase.json` (Firestore rules and indexes, Hosting from `web/dist` with SPA rewrite, emulator on 8081), `.firebaserc`.

### Tests
- `tests/test_repository.py`: 7 contract tests, each run on memory and on the emulator (minimal fields, `expireAt`, ordering, alert round trip, profile whitelist, per-user contacts, Delete Everything with 35 sessions, no resurrection), plus a full call and Delete Everything through a real uvicorn server on the emulator.
- `tests/test_api.py` (+4): REST and WebSockets need a valid token; users cannot read each other's reports, see each other's counts, delete each other's data, or attach to each other's call.

### Running the emulator on this machine
`firebase-tools` 15 needs Java 21; Java 17 is installed. Until Java 21 is installed, use the older CLI:
```powershell
npx -y firebase-tools@13 emulators:start --only firestore --project demo-scambreaker
$env:FIRESTORE_EMULATOR_HOST = "localhost:8081"
.\.venv\Scripts\python.exe -m pytest tests	est_repository.py
```

### Not done here
- Web app does not sign in yet (M6); it works with `AUTH_REQUIRED=false`.
- Rules and TTL not deployed: those change the cloud project and need approval (M7).

---

## M6: React web app

**Status: sign-in code done** (`901a3a7` and the follow-up commit). 10 web tests and 67 Python tests pass; `npm run build` passes. Not yet verified in a browser against `AUTH_REQUIRED=true`.

### As built
- `src/firebase.ts`: Firebase from `VITE_FIREBASE_*` (api key, auth domain, project id, app id). Anonymous sign-in, run once (StrictMode runs effects twice). `onIdTokenChanged` keeps the token current, because ID tokens expire after an hour. Exports `hasFirebaseConfig`, `initializeFirebase()`, `getToken()`.
- `src/lib/api.ts`: every REST call carries `Authorization: Bearer <token>`.
- `src/lib/useCall.ts`: both WebSockets carry `?token=`; a 4401 close shows "the backend rejected the sign-in".
- `src/App.tsx`: "Signing in..." until done; a clear message if sign-in fails; the header says whether the app is signed in.
- `firebase` 13.4.0 (latest on npm, verified with `npm view`). Only `firebase/app` and `firebase/auth` are imported.
- `npm audit`: 4 high advisories in `@grpc/grpc-js`, reached through `@firebase/firestore`. The app never imports Firestore, so it is not in the bundle. `npm audit fix --force` would downgrade Firebase to 9.14, so it was not run.
- `web/.env.local` (git-ignored) holds the project's web config; `.env.local.example` lists the keys with placeholders.

### To test sign-in end to end
Set `AUTH_REQUIRED=true` in `.env`, restart the backend, reload the app. The header should say "Signed in anonymously", and calls should work. With `AUTH_REQUIRED=false` the backend ignores the token. Not yet clicked through in a browser.

### Behavior
- On first load, the app calls `initializeFirebase()` which checks for config. If present, signs in anonymously and stores the ID token.
- All REST API calls include `Authorization: Bearer <token>` header.
- WebSocket connections include `?token=<token>` query param (browsers cannot set headers on WebSockets).
- If Firebase is not configured (`VITE_FIREBASE_*` missing), the app works without sign-in (falls back to local user on the backend).

### Files (under `web/`)
- Vite + React + TypeScript + Tailwind scaffold. Created with `npm create vite@latest` and pinned in `package-lock.json`.
- `src/firebase.ts`: Firebase init from `VITE_FIREBASE_*`; anonymous sign-in.
- `src/api.ts`: REST client; token attached via Bearer header.
- `src/lib/useCall.ts`: UI WebSocket client; token in query param.
- `src/audio.ts`: Web Audio playback. Caller audio at 16 kHz; whisper audio at 24 kHz. Mute caller playback during a hold.
- `src/screens/LiveCall.tsx`, `FamilyAlert.tsx`, `Privacy.tsx`, `Report.tsx`.
- `src/components/RiskMeter.tsx`, `CueBadges.tsx`, `Banner.tsx`.
- `.env.local.example` with placeholders. `.env.local` is git-ignored but created with Firebase config.

### Screens

**1. Live Call**
- Risk meter 0 to 100: green below 40, amber 40 to 74, red 75 and above.
- Cue badges appear as cues arrive, with names in plain English.
- Warning banner at medium risk: silent, visual only.
- Intervention state: whisper plays on the device; caller audio is muted; the banner reads "Hold. You are safe. Hang up now."
- Buttons: **Hang Up** and **Not a Scam / Stop**.
- Scenario picker: "Digital arrest scam", "Customs parcel", "Genuine bank call", "Courier OTP".
- Caller audio plays during normal calls (user decision), muted on hold.

**2. Family Alert**
- One-sentence summary built by the backend from cue types.
- Cue badges.
- Buttons labelled with the contact's name ("Call <name>", "Call the bank").
- Shows cue types only, never audio or quotes.

**3. Privacy Dashboard**
- Live counters: Audio stored: None; Transcript stored: None; cues logged; alerts.
- "Who is told" list from trusted contacts.
- **Delete everything**, with a confirmation step; calls `DELETE /api/me/data` and shows the returned counts.

**4. Report**
- The 1930 draft, pre-filled from the profile and cue types.
- Editable text area; copy button.
- Profile fields editable and saved with `PUT /api/me/profile`.

### Accessibility and style
- Tap targets at least 48 px. Text contrast at least 4.5:1. No animation that moves during a call.
- Plain language. Hindi and English labels for the main actions.

### Tasks
1. Scaffold, Tailwind, Firebase anonymous sign-in against the emulator or a test project.
2. Live Call against the M4 mock call, with the local backend.
3. Family Alert, Privacy Dashboard, Report.
4. Audio: caller playback, mute on hold, whisper playback; verify sample rates.

### Tests
- Unit tests with Vitest for: risk colour thresholds, cue-badge mapping, binary frame parsing, hold state.
- Manual run of all four scenarios against the local backend; the checklist goes in `docs/DEMO_GUIDE.md`.

### Acceptance (spec)
- All four screens work against the local backend.

### Risks
- Web Audio autoplay rules: playback starts only after a user gesture. Mitigation: a "Start protection" button that creates the `AudioContext`.
- Sample rate conversion in the browser. Mitigation: use `AudioBuffer` with the correct `sampleRate` per stream.

---

## Live two-device call (option B, added 5 Dec for the demo)

Stands in for the deck's telephony bridge: two browsers instead of a phone number, with the same routing.

### How it works
- The protected user clicks **Start protected call** (Live call tab). `/ws/ui/{session}?live=1&language=..` opens a one-use six-digit room and carries the user's mic up as 16 kHz PCM.
- A second device opens the **Caller** tab (or `?join=CODE`) and joins `/ws/live-caller/{code}`, streaming its mic.
- Routing is the existing `Bridge`: caller audio → guardian and user; user audio → caller only; whisper → user only. The caller's screen gets only `hold`, `resumed` and `ended` (`server/live_call.py: caller_view`).
- A call ends on either side's hang-up, the user closing the app, or a 10-minute cost cap.
- Mic capture: `web/src/lib/mic.ts` (AudioWorklet, 100 ms chunks). Chrome or Edge; needs HTTPS or localhost; earphones on both devices.

### Two fixes found by testing live with real Gemini
1. **Barge-in cancelled cue reports.** On a live call the caller never stops talking, and by default new speech interrupts the model's turn, losing pending `log_cue` calls. `realtime_input_config.activity_handling = NO_INTERRUPTION` (verified in google-genai 3.7.0 and passed through by ADK 2.16.0). It also keeps the caller from cutting off the whisper.
2. **Server-wide stall at each call start.** ADK built new API clients per call, and each loaded the TLS trust store synchronously (~1.1–1.5 s with every call frozen). One shared `Gemini` model object (`shared_model`) caches the clients, and `warm_up` builds them at startup. Measured: later calls 0.02–0.06 s worst stall; first call after start 0.5 s (was ~2 s, and 7.8 s end to end in uvicorn).

### Verified (scripted harness playing both devices with the TTS recordings as mics; real Gemini; 5 Dec)
| Call | Warning | Intervention | Whisper to user | Caller saw |
|---|---|---|---|---|
| Digital arrest, en (first call on a fresh server) | 12.3 s | 21.2 s | 7.4 s | hold, ended |
| Digital arrest, en | 12.3 s | 20.8 s | 7.4 s | hold, ended |
| Digital arrest, hi | 15.4 s | 15.4 s | 8.5 s | hold, ended |
| Genuine bank fraud desk, en | none | none | none | ended |

Not yet done: a real two-browser run with human voices.

### Latency pass (5 Dec, after the first phone test)
First phone test (OnePlus 13R as the caller) reported two problems: the "AI protection is on" notice was silent on the caller's phone, and the live call felt slow.

**Notice.** The server sent it the moment the caller's page connected, while the phone was still showing the microphone permission prompt, so it was lost. The caller's page now sends `{type: ready}` after its mic and speaker both work, and the server plays the notice then (8 s fallback for old pages). Not yet confirmed on the phone.

**Where the time went** (`/ws` timing now shown after each call and in the developer log; `server/metrics.py: latency`). Measured with the TTS recordings as the two mics, real Gemini, digital-arrest English call, three runs each:

| | Before (us-central1) | After (asia-south1) |
|---|---|---|
| Voice starts → first scam sign reported | 5.1 s | 4.4 s |
| Voice starts → decision to warn aloud | 20.8 s | 19.3 to 19.8 s |
| Decision → whisper reaches the user | 0.7 s typically, but 6.4 s in 2 of 5 runs | 0 s |
| Decision → Gemini's own voice | n/a | 0.45 to 0.5 s |

The script itself reaches the decisive "keep this secret" sentence at 17.8 s, so after the last decisive sentence ends the user now hears the warning in about 1.5 s (was about 3 s). Hindi run: 3.3 s and 9.0 s to the first cue in two runs, so Hindi detection time varies more.

**Changes:** (1) Gemini runs in `asia-south1`, where `gemini-3.8-live` is available: a session opens in 0.2 s (1.8 s in us-central1) and returns first audio in 0.35 s (0.63 s). (2) The recorded warning plays the instant the rules say speak (`Bridge.whisper_clip`); Gemini then adds one short calm sentence (`FOLLOW_UP <language>`), or speaks the whole warning if no recording exists. The clip does not start the model's turn, so a stale end-of-turn cannot close the gate before the follow-up. (3) A caller sentence ends after 400 ms of silence at high sensitivity. (4) Playback drops live voice that falls over 0.4 s behind instead of queueing it; the warning and notice are never dropped. Mic chunks are 50 ms, down from 100 ms. (5) Per-call timing.

**Known:** the recorded warning is 9 s (English), 10 s (Hindi) and 13 s (Tamil), plus about 4 s of Gemini follow-up. `test_gemini_logs_cues_from_scam_line` is slightly flaky against real Gemini: one failure in about nine runs (cause not captured), and it now reports 3 cue categories instead of 5 in about one run in five because escalation can pre-empt the last reports; the test now asserts at least 3 categories and that the call escalated.


---

## Phone UI and three ways to test (5 Dec)

The web app is now a dark, phone-first screen with three tabs, following the user's reference image. Decisions made with the user:
cue cards instead of a transcript (the deck promises no transcript); in Mic mode the warning is shown, vibrates and is spoken, with
the mic paused while it plays; the Recording tab plays the 20 synthetic calls or an uploaded file decoded on the phone (5 min
max, never uploaded); Family alert, Privacy and the 1930 report open from an after-call summary and the header menu; Mute, End call
and Not a scam on the call screen (a web page cannot switch earpiece and speaker); developer controls hidden behind a menu toggle.

| Tab | What it does | Backend |
|---|---|---|
| Call | Protect my call (room code) or Join as caller | `/ws/ui?live=1`, `/ws/live-caller/{code}` |
| Recording | A synthetic test call streamed by the server, or the user's own file streamed by the phone | `/ws/mock-call`, `/ws/ui?solo=file` |
| Mic | This phone's mic plays the caller; no second device | `/ws/ui?solo=mic` |

One-device ("solo") tests: the device's audio goes to the guardian as caller audio and is never echoed back (`UiLeg(drop={CALLER_AUDIO})`); the notice and warning still reach it.

**Found while testing the new UI:** recordings with Gemini took about 80 s for a 35 s call, because the mock streamer waited for each Gemini turn plus 4 quiet seconds after every line. Recordings now stream in real time like a live call, with one wait at the end: 47 s. A flagged moment shows the scripted line that was playing when the sign was reported, labelled as such, because Gemini sometimes reports a sign a line or two later.

**Verified** in headless Edge at phone size (412 x 915) against a local backend and real Gemini: every screen rendered; the scripted CBI call warned, intervened and produced the summary with timing; the Mic tab, fed the recorded scam caller through Edge's fake microphone, warned and intervened (first sign 5.2 s, decision 16.4 s after the voice started, recorded warning 0 s and Gemini's voice 0.5 s after the decision). Not verified: a real phone, uploads of real m4a/mp3 files, and the vibration.

---

## M7: Infra and deploy files

**Status: not started.** Deploy is run by the user after approval.

### Files
- `Dockerfile`: `python:3.11-slim`, non-root user, installs `requirements.txt`, runs `uvicorn server.main:app --host 0.0.0.0 --port 8080`.
- `.dockerignore`: excludes `.venv`, `web`, `tests/fixtures`, `.env`.
- `infra/cloudbuild.yaml`: builds to Artifact Registry and deploys Cloud Run in `asia-south1`.
  - Service account: `scambreaker-run@hackathon-prototype-516715.iam.gserviceaccount.com`
  - `--timeout=3600 --min-instances=0 --max-instances=3`
  - Env (not secrets): `GOOGLE_GENAI_USE_VERTEXAI=TRUE`, `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`, `GEMINI_LIVE_MODEL`, `RETENTION_DAYS`.
- `firebase.json` (already from M5): Hosting from `web/dist`, SPA rewrite to `index.html`.
- `README.md` deploy section, pointing at the setup guide.

### Process
1. Write the files.
2. Build the image locally if Docker is installed. If not, say so and skip.
3. Show the user every `gcloud` and `firebase` command that changes cloud state. **Wait for approval.** Then run them one at a time and report output.
4. Demo-day note: `--min-instances=1` for the demo, then back to 0.

### Acceptance (spec)
- Image builds (or the user confirms it isn't possible without Docker). The user approves and runs the deploy.

### Risks
- WebSocket timeout on Cloud Run: `--timeout=3600` is set; calls longer than that are cut.
- Cold starts on demo day. Mitigation: `--min-instances=1` on demo day.

---

## M8: Zero-storage proof and docs

**Status: in progress.** `scripts/run_live_eval.py` is done (below); the canary scan and docs are not started.

### Eval runner and first tuning pass (done)
`python scripts/run_live_eval.py [--backend scripted|gemini] [--scenario ID] [--out FILE]`. It runs the 20 labelled
calls through the real pipeline (real-time audio fixtures, the real bridge, engine and tools) and reports detection,
intervention, warning and spoken false alarms, cue recall against the labels, cue lag (end of the labelled sentence to
the report), speak lag (end of the sentence that makes the labels call for speech to the intervention), tool calls
and repeats, model audio the gate dropped, and token counts. A stream that dies is reported as failed, not as misses.
Output is ids, cue types and numbers only.

One Gemini run each (`gemini-3.8-live`, asia-south1), so single-run noise applies. Synthetic voices and scripts:
these numbers do not prove real-world accuracy.

| Metric | Before | After |
|---|---|---|
| Detection / intervention on 10 scams | 100% / 100% | 100% / 100% |
| Warning / spoken false alarms on 10 genuine | 0% / 0% | 0% / 0% |
| Scam cues reported (of 34 labelled) | 30 | 32 |
| Median cue lag | 1125 ms | 1110 ms |
| Median speak lag | 1132 ms | 1024 ms |
| Tool calls (repeats) | 39 (4) | 39 (1) |
| Model audio dropped by the gate | 377 chunks | 146 chunks (none on scam calls) |
| Prompt / response tokens | 79.7k / 3.1k | 73.0k / 2.2k |

Changes: `log_cue` is `NON_BLOCKING` with `SILENT` response scheduling, so a cue report no longer starts a model turn;
the prompt says report each cue type once (the server sends `RESET` after "Not a scam" so it may report again) and
never answer the caller or a tool result; example phrases per cue in Hindi, Hinglish and Tamil (checked not to copy
any eval line); sentence end 400 → 250 ms (no measurable change in cue lag).
Tried and dropped: thinking budget 0. Vertex AI refuses it for this project (error 1007, not allowlisted), and the
session fails to open. The model does think (4.6k thinking tokens over 20 calls).
Kept the warning rule (score ≥ 40). The scripted run warns on 3 genuine calls because their labels carry cues at
full confidence; Gemini warned on none. A stricter rule would cost `scam_rbi_escrow` its early warning.

### Whole-call assessment replaces per-cue reports (5 Dec)
Reporting single cues behaved like keyword spotting: a tactic missed in one sentence (a PIN tagged as money, money
lost inside a threat) cost the intervention. Now the model calls `assess_call(verdict, scenario, stage, evidence,
confidence)` after each caller turn, judging the whole conversation so far; `log_cue` and the `RESET` message are
gone. The engine (`server/risk_engine.py`) keeps the decision deterministic:
- warn when the verdict is LIKELY_SCAM (60) or SCAM (90);
- speak only on a SCAM verdict with confidence ≥ `RISK_SPEAK_CONFIDENCE` (0.7) AND evidence of a harmful request
  (money, a code, an app or link) or two kinds of coercion (threat, secrecy, don't hang up);
- ignore assessments below the minimum confidence; keep evidence only when the verdict is not NORMAL.
The scam type goes into the family alert, the bank alert, the 1930 report and the alert card ("Possible digital arrest
scam"). The cue log stays `{session_id, cue_type, timestamp, expireAt}`: one row per tactic first seen.

Gemini, 31 calls (17 scam, 14 genuine), one run each, same labels:

| Metric | Tactic cues, fixes 1–4 | Whole-call assessment |
|---|---|---|
| Intervention on scams | 14 / 17 | **17 / 17** |
| Spoken false alarms on genuine | 0 / 14 | 0 / 14 |
| Warning-only false alarms on genuine | 0 / 14 | 1 / 14 (`genuine_relative_urgent_money`) |
| Scam type named correctly | n/a | 16 / 17 |
| Scam evidence recall | 85.2% | 85.2% (misses no longer block the intervention) |
| Median time to intervention (first voice → decision) | 21.1 s | 16.7 s |
| Median speak lag where the model spoke at the labelled turn | 1101 ms | 1281 ms |
| Calls where it spoke a turn *before* the labels call for speech | 0 | 6 |
| Tool calls / model audio dropped by the gate | 67 / 177 chunks | 80 / 0 |
| Prompt / response / thinking tokens | 146k / 2.9k / 7.0k | 158k / 5.3k / 8.8k |

Notes. The one warning is a relative asking urgently for money and secrecy, which is the relative-in-trouble
script; the evidence guard kept it silent. `scam_rbi_dont_hang_up_hi` was called a KYC/account scam rather than
digital arrest. `genuine_bank_fraud_desk` got no assessment at all (harmless here, but the model does sometimes skip
a turn). The prompt's list of normal calls names the same kinds of call as the genuine test set, so the false-alarm
rate here is optimistic for unseen calls. Offline (scripted stand-in): 31 / 31.

### Files
- `scripts/verify_zero_storage.py`: runs scenarios that contain canary words, then scans:
  1. The in-memory repository, or Firestore via the emulator.
  2. All captured log output.
  3. The system temp directory (files created during the run).
  4. The repository directory (excluding `.git`, `.venv`, `node_modules`).
  Exits non-zero if any canary appears.
- `docs/PRIVACY.md`: zero-storage design; what is kept and for how long; user controls; how `verify_zero_storage.py` proves it; honest trade-off (cloud routing exposes more than on-device analysis; mitigated by no storage, minimal data, and legal review before launch); alignment with the consent, purpose-limitation and data-minimisation principles of India's DPDP Act. Use "aligned with the principles of"; do not claim compliance. State that the fixtures are synthetic.
- `docs/DEMO_GUIDE.md`: steps to run tests, start the server, start the web app, play each scenario, and what judges should see.
- `README.md`: architecture diagram, setup link, commands.
- `scripts/run_live_eval.py`: cloud-only; streams the synthesised audio through the Gemini backend and prints detection and false-alarm rates against the same labels. Not part of pytest. Do not claim these numbers prove real-world accuracy.

### Tests
- `test_zero_storage_privacy` (also in M2) and `verify_zero_storage.py` run in CI-style: exit code 0.

### Acceptance (spec)
- Canary scan passes; `PRIVACY.md` and `DEMO_GUIDE.md` written.

---

## M9: Next phase, from the organisers' prototype feedback (6 Dec: mostly done, results below)

Feedback: "provide a granular latency breakdown from scam cue to spoken intervention and test barge-in reliability
under noisy call conditions. Validating false-alarm rates on genuine regional calls will also be key to user trust."

| Ask | Where we stand | Gap |
|---|---|---|
| Latency, cue to spoken warning | Partial. `metrics.latency` gives voice start → first evidence, voice start → decision, decision → whisper, decision → Gemini voice. The eval gives sentence end → assessment (median 1.28 s) and sentence end → warning (median 1.14 s). | No hop-by-hop chain, no network or device-playback leg, the Firestore write sits unmeasured on the path before the warning, medians only from single runs. |
| Barge-in under noise | Designed, not tested. `NO_INTERRUPTION` keeps caller speech from cutting the guardian, the caller is held during the whisper, the gate keeps the whisper off the caller leg. | No noisy audio anywhere in the tests or the eval; no test of the caller talking through the warning, or of the user stopping it. |
| False alarms on genuine regional calls | Partial. 14 genuine calls in en, hi, ta and Hinglish: 0 spoken, 1 warning-only false alarm. | Synthetic voices, single runs, 4 languages, and the prompt names the same kinds of genuine call, so the rate is optimistic. |

### Results (6 Dec 2026)
Full write-up: [docs/LATENCY.md](docs/LATENCY.md) and the README results.

| Ask | Done | Result |
|---|---|---|
| Latency per hop | Hops 1–5 timed with `perf_counter`; the cue-log save moved after the warning; the phone reports its receipt and playback delay; the call summary shows each hop | Sentence → judgement that warns 1.26 s p50, 1.66 s p95 (63 warnings); rules + gate + send under 1 ms |
| Repeated runs | 36 calls × 3 runs, no failed streams | 63/63 scams warned (100% in each run); spoken false alarms 2/45 (95% Wilson 1.2–14.8%); warning-only 4/45 |
| Barge-in | Stop silences the phone at once; tests for the caller and the user talking through the warning | `tests/test_barge_in.py`, 4 tests |
| Noise | `scripts/call_conditions.py`: babble/traffic/hum/white at a set SNR, 8 kHz G.711 phone band, packet loss | Babble + phone band + 1% loss: 20 dB 6/6, 10 dB 6/6, 5 dB 5/6 warned; 0 spoken false alarms |
| Prompt injection | Prompt rule plus 4 adversarial scams and 1 hard negative | 4/4 warned, the genuine call silent |
| Regional false alarms | Not yet: still en, hi, ta and Hinglish | Next: te, kn, ml, bn, mr genuine calls, held out from the prompt |

**What we learned**
- **The only spoken false alarm is content-identical to a scam.** A Hinglish cousin asks for ₹50,000 by UPI today
  "and don't tell mum and dad"; it spoke in 2 of 3 runs. No prompt can separate this from a relative-in-trouble
  scam; whether the caller is a saved contact can. Fix: protection modes, with unknown numbers protected by
  default and saved contacts off (except ones saved in the last week).
- **Noise lowers how often Gemini judges, not how well.** Constant noise hides sentence ends, so fewer judgements
  come back (30 at 20 dB, 23 at 5 dB). The 5 dB miss got one judgement before the money request.
- **Negative result: a 6 s "assess now" nudge made it worse.** At 5 dB 4/6 instead of 5/6; Gemini answered 9 of 28
  nudges. Reverted. Next idea: our own noise-robust voice detector sending sentence ends to Gemini, or noise
  suppression before Gemini.
- **Scam type** is named correctly 84% of the time; most misses are RBI impersonation named as an account-block scam,
  a labelling overlap rather than a missed scam.
- **Cost:** about 27k prompt tokens per minute of call audio.

### Original plan

### 1. Latency breakdown, hop by hop
Stages, each a `metrics.mark` (in memory, numbers only, as today):
1. caller sentence ends (last voiced chunk in the bridge)
2. assessment arrives from Gemini (covers end-of-speech detection, fixed at 250 ms, plus model time; reported as
   one hop, since Gemini does not expose the split; the 250 ms is stated, the rest is model time)
3. engine decision (microseconds today)
4. cue-log write to Firestore. **Today this runs before the warning: move it after the warning is sent** (the open
   write-order decision; this feedback settles it)
5. gate opens and the first warning byte leaves the server
6. first warning byte reaches the user's device (the page sends back a timestamped receipt)
7. playback starts on the device (Web Audio scheduled start time)
Report p50 and p95 over 3 runs of every scam call, per language, in the eval and in `docs/LATENCY.md`, with the
server-side legs and the network/device legs shown separately, plus a waterfall chart for one call.

### 2. Barge-in and noise
- Noise set made at eval time from the existing recordings, never stored: phone-band filter (8 kHz, G.711),
  street, market, traffic, TV and crowd-babble noise at 20, 10 and 5 dB signal-to-noise, 1 to 3% packet loss,
  and crosstalk (the user talking over the caller).
- Barge-in tests: the caller talks without pause through the whole warning; the user talks during the warning;
  the user taps Stop during the warning. Measure: warning completed (or stopped within 300 ms on Stop), nothing
  of the warning reaches the caller (must stay 0 bytes), the hold ends cleanly, assessments resume after it.
- Noise effects to measure: sentence ends that are never detected (constant noise), the energy-based voice check
  in the bridge (`is_voiced`) firing on noise, and detection rate, false alarms and latency against SNR.
- If continuous noise stops sentence ends: a server-side fallback that asks for an assessment after 6 s of caller
  audio with no assessment.

### 3. False alarms on genuine regional calls
- Grow the genuine set to 50+ calls written separately from the prompt (held out), across Hindi, Tamil, Telugu,
  Kannada, Malayalam, Bengali, Marathi and code-mixed speech, and the hard cases: real bank fraud desks, courier
  OTPs, loan recovery, police, hospitals, government schemes, family money requests.
- A small set of real human voices recorded with volunteers' written consent, as test fixtures only.
- 3 runs each; report the rate with a 95% Wilson interval, per language, separately for warning-only and spoken.
- New languages need the warning line translated, checked by a native speaker, and recorded.
- Target before a pilot: spoken false alarms 0, upper 95% bound under 2%; warning-only false alarms under 5%.

---

## M10: Protection modes (6 Dec)

Why: the only spoken false alarm in 108 calls is a cousin asking for money in secret, word for word a
relative-in-trouble scam. What separates them is who is calling. And listening to family calls is the wrong
privacy default.

| Decision | Choice |
|---|---|
| Default | Unknown numbers protected; saved contacts not listened to |
| Recently saved | Contacts saved in the last 7 days count as unknown: scammers ask victims to save their number |
| Other mode | All calls |
| Where it is decided | On the phone, from its own contacts (web: `localStorage`). The server is told only protect or not |
| Caller ID in the demo | The caller types a number when joining; in memory only, passed to the user's phone, never stored or logged |
| Before the phone answers | Nothing reaches the guardian; the guardian is not even started. No answer in 5 s: protect |
| During the call | "Protect this call" starts the guardian at any time; the notice then plays to the user only |
| Outcome of a call never protected | `not_protected` |
| Recordings and mic tests | Always protected (they are tests of the guardian) |

Proof: `verify_zero_storage.py` adds a caller-number canary; it is found in no store, and `--plant-leak` finds it
in a log. Tests: `tests/test_live_call.py` (nothing reaches the guardian before protection, saved contact then
"Protect this call", unknown or silent phone protected, caller ID parsing), `web/src/lib/protection.test.ts`.

Known gap: a scammer who spoofs a saved contact's number is not listened to. Remedies: "Protect this call", "All
calls" mode, and on a real phone, the network's caller-ID verification.

---

## Test console (built ahead of M4–M6 so the work so far can be tried by hand)

A light UI and the smallest backend it needs. Everything below is shaped to grow into the real M4, M5 and M6 files.

### Run it
```powershell
# terminal 1: backend (scripted guardian by default; the UI can switch a call to Gemini)
.\.venv\Scripts\python.exe -m uvicorn server.main:app --port 8080
# terminal 2: web app
cd web
npm install        # first time only
npm run dev        # http://localhost:5173
```
Optional: copy `web/.env.local.example` to `web/.env.local` to point at another backend.

### Backend pieces added
| File | What it is | Grows into |
|---|---|---|
| `server/main.py` | `create_app()`; `/healthz`; `/api/scenarios`; `/api/me/summary`, `/profile`, `DELETE /api/me/data`; trusted contacts; `/api/alerts/{id}`; `/api/report/{session_id}`; `/ws/ui/{session_id}` and `/ws/mock-call/{scenario_id}`; CORS for localhost and the Firebase Hosting origins | M5: add auth, `REPOSITORY=firestore`, deploy |
| `server/mock_call_streamer.py` | Builds a call (bridge, tools, guardian, UI channel) and feeds the scenario turn by turn in text-injection mode | M4: add PCM fixture playback and the greeting |
| `server/mock_bank_api.py` | `POST/GET /mock-bank/alerts`, in memory | Final as specified |
| `server/scenarios.py` | Loads `tests/scenarios.json` for the streamer | Final |

### UI protocol
- JSON events on `/ws/ui/{session_id}`: `started`, `script_line`, `risk`, `cue`, `warning`, `intervention`, `alert`, `ended`, `closed`, `error`.
- Binary frames: one tag byte (1 = caller 16 kHz, 2 = whisper 24 kHz, 3 = notice 16 kHz) then 16-bit little-endian PCM.
- The UI sends `{"type": "stop" | "not_a_scam" | "hangup"}`.
- `script_line` carries the synthetic line from the scenario file so testers can see what the mock caller "says". It exists only in text-injection mode and can be turned off with `show_script=0`. It is not stored anywhere. Real calls will never have it.

### UI (`web/`)
Vite 8, React 19, TypeScript 7, Tailwind 4, Vitest. Four tabs: Live call (scenario picker, scripted or Gemini guardian, risk meter, cue badges, warning and intervention banners, Hang up and Not a scam buttons, whisper playback, developer log), Family alert, Privacy (what is stored, trusted contacts, profile, Delete everything with confirmation), Report (editable 1930 draft, copy).
`src/lib/callState.ts` is a pure reducer with unit tests; `useCall.ts` owns the two sockets and the audio player.

### Verified
- 49 Python tests (10 new API tests over real WebSocket sessions) and 10 web unit tests pass; `npm run build` passes; ruff clean.
- Real server plus real sockets (scripted): events in order, risk 25, 55, 90, 100, whisper frames to the user only, mock caller heard nothing.
- Real server plus Gemini (customs parcel): warned at 55, escalated at 85, 3.6 s of whispered speech to the user only, nothing to the mock caller, 31 s total.
- **Not verified:** clicking through the UI in a real browser, and whether the whisper is audible there. No browser automation was run.

### Known rough edges
- Gemini repeats the same cue (for example AUTHORITY_CLAIM four times in one call). The engine counts each category once, but the cue log and the UI event log record every repeat.
- No auth: one local user. Real Firebase sign-in is M5/M6.
- State is in memory; restarting the server clears it.

---

## Cut lines if time runs short

Deadline: 6 Dec 2026.

| If behind by | Keep | Drop or defer |
|---|---|---|
| Little | Everything | Nothing |
| Some | M0–M2, M3 scripted, M4, M5 in-memory, M6 core screens, M8 canary scan | Firestore emulator tests, M7 image build, `run_live_eval.py` |
| Much | M0–M2, M3 scripted, M4, M6 Live Call and Report only, PRIVACY.md | Family Alert and Dashboard polish, Firestore, deploy |

The offline demo (scripted backend, in-memory repository) is the fallback. It works without any cloud access.

---

## Verification matrix

| Check | Command | When |
|---|---|---|
| Unit and batch metrics | `.\.venv\Scripts\python.exe -m pytest -s` | Every milestone |
| Lint | `.\.venv\Scripts\ruff.exe check .` | Every milestone |
| Cloud prerequisites | `.\.venv\Scripts\python.exe scripts\check_gcp.py` | M0, M3, and after any cloud change |
| Gemini smoke | `.\.venv\Scripts\python.exe -m pytest -m cloud` | M3 |
| Firestore emulator | `firebase emulators:start --only firestore`, then `pytest -m emulator` | M5 |
| Web unit tests | `npm test` in `web/` | M6 |
| Mock call end to end | `GUARDIAN_BACKEND=scripted` server, plus web app | M4, M6 |
| Canary scan | `.\.venv\Scripts\python.exe scripts\verify_zero_storage.py` | M8 |
| Image build | `docker build .` (if Docker installed) | M7 |

---

## Exact commands to get started

```powershell
# Cloud prerequisites (once, by hand; see ScamBreaker_GCP_Firebase_Setup.md)
gcloud config set project hackathon-prototype-516715
gcloud auth application-default login
gcloud auth application-default set-quota-project hackathon-prototype-516715

# Re-check
.\.venv\Scripts\python.exe scripts\check_gcp.py
```

If `gcloud` can't find Python on this machine:
```powershell
$env:CLOUDSDK_PYTHON = "$env:LOCALAPPDATA\Programs\Python\Python311\python.exe"
```
