# ScamBreaker privacy

ScamBreaker listens to phone calls, so it is built to keep nothing from them. This page says what it hears, what it
keeps and for how long, what you control, how we prove it, and where the limits are.

## In one sentence
The caller's voice is analysed live and thrown away. ScamBreaker keeps only labels, such as "THREAT at 14:02",
never audio and never words, and those labels delete themselves after 7 days.

## What ScamBreaker hears
| Audio | Goes to the AI guardian (Gemini)? | Kept? |
|---|---|---|
| The **caller's** voice | Yes, streamed live for analysis | No |
| **Your** voice | Yes, streamed live and mixed with the caller's, so it can tell checking from complying. Never while ScamBreaker is speaking to you | No |
| The spoken warning | It is played to you only; the caller never hears it | No |

- **Saved contacts are not listened to** by default. Only unknown numbers, and contacts saved in the last 7 days,
  are protected. Until the phone says "protect", no audio of the call reaches Gemini at all. The user can switch to
  "All calls", or tap "Protect this call" during any call.
- **Your contacts stay on your phone.** The phone decides whether to protect a call; the server is told only yes or
  no. In the web prototype there is no phone network, so the caller types their number and it passes through the
  server, in memory only, to the protected phone. It is never stored or logged (the proof below checks this).
- **Why your side too:** the same words ("bhai, paise bhej de, mummy ko mat batana") come from a real cousin and from
  a scammer. Your side shows whether you are checking (a video call, calling back on the saved number) or doing what
  the caller asks (reading out an OTP). It is analysed like the caller's: live, never stored, never transcribed. A
  deployment can switch it off with `HEAR_USER=false`, which brings back caller-only analysis.
- Gemini Live runs on Google Cloud Vertex AI in **Mumbai (asia-south1)**.
- Transcription is switched off in both directions, and the agent framework is set not to save audio
  (`input_audio_transcription=None`, `output_audio_transcription=None`, `save_live_blob=False`, checked by tests).
- Gemini's only output is a judgement made of fixed values: a verdict, the kind of scam, the stage, the tactics
  seen and a confidence. It returns no text and no transcript.
- Anything else Gemini says is dropped by the server. The one exception is the warning, played only when the rules
  engine decides to speak.

## What is kept, and for how long
| Record | Fields | Deleted |
|---|---|---|
| Call session | your anonymous id, highest risk score, outcome, start and end time | after 7 days |
| Warning sign | session id, the sign's type (for example `THREAT`), time. **Nothing else, ever** | after 7 days |
| Family alert | your anonymous id, session id, a summary built from sign types only, the sign types, time | after 7 days |
| Your profile | name, phone, city: only if you enter them, to pre-fill the 1930 report | until you change them |
| Trusted contacts | name, phone, relation: the people you choose to alert | until you change them |

- **Automatic deletion:** the 7-day deletion uses Firestore TTL. It is switched on for sessions, warning signs and
  alerts in the deployed project. Firestore removes expired records in the background, usually within a day of
  expiry. The period is set by `RETENTION_DAYS`.
- **Who can read it:** only the ScamBreaker server reads or writes the database. The database rules deny every
  direct access from the app or the browser (`infra/firestore.rules`). The server checks that every record it
  returns belongs to the signed-in user.
- **Identity:** your identity is an anonymous Firebase sign-in, with no email and no phone number required.
- **The bank alert** carries the session id, the sign types and the kind of scam. Nothing about you or the call.
- **The 1930 report draft** is made when you open it, from your profile and the sign types and times. It is not
  stored.
- **The report agent** is a second Gemini model (text only) that writes the summary line in that draft and a
  message you can send to family, in your language. It runs only when you open the Report screen, never during a
  call, and it is given three things: the kind of scam, the sign types, and the language. It is not given audio,
  words from the call, your name or your phone number (the draft fills those in on the server). If it is slow or
  fails, you get the plain draft. Its output is shown to you and not stored.
- **Logs** hold session ids, sign types, decisions and error class names. Any long string from the model libraries
  is replaced with `<redacted>` before it is written.
- **Timing figures** (how long each step took) are kept in memory during the call and cleared when it ends.

## What you control
- **Stop / Not a scam:** ends the warning at once, also on your phone, and pauses warnings for 3 minutes.
- **Delete Everything:** removes all your sessions, warning signs, alerts, trusted contacts and profile
  immediately, without waiting for TTL, and the saved-contact list and settings kept on your phone. The Privacy
  screen shows how many calls, signs and alerts there are first. You are signed in anonymously, so nothing else
  about you exists to delete.
- **Your profile and trusted contacts:** you edit them yourself, and Delete Everything removes them.
- **Protection status:** if the AI guardian's connection drops, the app says "Protection paused" while it
  reconnects, and "Protection is off for this call" if it cannot. It never looks protected when it is not.

## How we prove it
`scripts/verify_zero_storage.py`:
1. **Canaries.** It makes fresh random canaries for each run: an English word and a Hindi word in every line of
   the calls, a byte pattern in every recording, and a phone number as the live caller's caller ID.
2. **Real calls.** It runs whole calls through the real app over its real connections: three recorded calls
   (a scam in English, a scam in Hindi, a genuine call), including the warning, both alerts and the report, and a
   live two-device call.
3. **Search.** It then searches every place that could keep something:
   - the database;
   - the bank's inbox;
   - every log record from every library at the most detailed level;
   - every temp file created during the run;
   - every file in the project.

   Each search covers every form a leak could take: plain text, JSON escapes, UTF-16, raw audio, hex, and base64
   at every alignment.
4. **Self-checks.** It first checks that it *can* find a planted canary. `--plant-leak` leaks on purpose (the
   words into a log, the audio into a temp file), and the check then fails and names both places.

| Mode | Result (6 Dec 2026) |
|---|---|
| Scripted guardian, in-memory store | **PASS**: 15 documents, 2 bank alerts, 25 log records, 0 temp files, 237 project files, no canary |
| `--plant-leak` | **FAIL as intended**: the words and the number found in a log record, the audio in a temp file |

`tests/test_scam_breaker.py::test_zero_storage_privacy` and `tests/test_verify_zero_storage.py` run the same
checks on every test run.

**Not covered:**
- the audio sent to Gemini, which is the service doing the analysis;
- the audio played to you, which is the call itself.

Both are in transit, not stored.
- `--backend gemini` runs the same proof through the real Gemini guardian.
- `--firestore-emulator` runs it against the Firestore emulator. It refuses to write to the real database.

## Honest trade-offs
- **Cloud, not on the phone.**
  - Analysing the call on Google Cloud exposes more than analysing it on the phone would.
  - We accept that for now because no on-phone model today understands scam conversations in Hindi, Tamil and
    English with this accuracy.
  - We limit the exposure: nothing is stored, the data is minimal, it is processed in India, and saved contacts
    are not analysed by default.
- **Hearing your side too.** It makes the guardian fairer to genuine family calls and quicker to catch a user who
  is about to share an OTP, at the cost of sending your voice to the analysis as well as the caller's. Your voice
  is treated exactly as the caller's: live only, never kept. `HEAR_USER=false` turns it off.
- **Google's handling** of what is sent to Gemini is governed by the Google Cloud terms for Vertex AI. Before any
  launch we will review the current Vertex AI data-governance terms, including any caching or abuse-monitoring
  settings, and turn off anything not needed.
- **The caller is not told.**
  - Nothing is spoken when protection starts, to the caller or to you: the screen shows whether the call is
    protected, and a scammer is not warned off.
  - Laws on one party monitoring a call differ, so this needs legal review before launch.
  - ScamBreaker never records, which is the main point of difference from call recording.
- **The test calls are synthetic.** Every recording in `tests/fixtures` is text-to-speech of scripts we wrote. No
  real person's voice or call is used.

## India's DPDP Act
ScamBreaker is designed to be **aligned with the principles of** the Digital Personal Data Protection Act, 2023.
We do not claim compliance; that needs a legal review before launch.

| Principle | How ScamBreaker follows it |
|---|---|
| Consent | You turn protection on and choose which calls; the screen shows when a call is protected |
| Purpose limitation | Data is used only to warn you, alert your family and draft your report |
| Data minimisation | Labels only: no audio, no words kept; saved contacts not analysed by default |
| Storage limitation | 7-day automatic deletion; Delete Everything at any time |
| Security | Server-only database access, anonymous sign-in, no keys in the code, processing in India |
