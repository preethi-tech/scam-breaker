# ScamBreaker

**A silent AI guardian for phone calls in India.** It listens to the whole call and keeps none of it. When the call turns into
a scam (digital arrest, fake KYC, investment and task-job scams, sextortion, fake customer care and more), it puts
the caller on hold and whispers a warning that only you can hear. Then it alerts your family and drafts your 1930
cybercrime report. It keeps no audio and no words from the call.

Built on **Gemini Live** (native audio, Vertex AI, Mumbai region) with the **Agent Development Kit**, Cloud Run and
Firestore. Hindi, Tamil, English and Hinglish.

## How it works

```mermaid
flowchart LR
    C[Caller's phone] -- caller audio --> B[Bridge]
    U[Your phone] -- your voice --> B
    B -- "both sides, mixed;<br/>never while warning you" --> G["Gemini Live guardian<br/>(ADK, Vertex AI asia-south1)<br/>silent; judges the whole call"]
    G -- "assess_call: verdict, scam type,<br/>stage, evidence, confidence" --> R[Rules engine]
    R -- warn --> S[Your screen: warning card]
    R -- speak --> A{Audio gate}
    A -- "warning, to you only;<br/>caller on hold" --> U
    R -- after the warning --> F[("Firestore<br/>labels only, 7-day TTL")]
    R --> FA[Family alert] & BA[Bank alert] & RP[1930 report draft]
```

1. **Gemini judges the whole conversation, not keywords.** After each thing the caller says, Gemini reports a
   verdict (normal, unclear, likely scam, scam), the kind of scam, how far it has got, the tactics it has heard,
   and how sure it is. That is one silent, non-blocking tool call, constrained to fixed values.
2. **Rules decide when to speak, not the model.**
   - Likely scam: a silent warning card on your screen.
   - Speaking needs all of these: a SCAM verdict, confidence of at least 0.7, and evidence of harm (a request
     for money, a code or an app) or two kinds of pressure (threats, secrecy, "don't hang up").
   - A wrong verdict alone can never make the phone talk.
3. **Only you hear the warning.**
   - The audio gate opens only when the rules say speak, and it can write only to your side of the call.
   - The caller is put on hold and hears nothing.
   - A recorded warning plays at once, then Gemini adds one calm sentence in your language.
4. **It hears both sides, and treats them differently.** The caller's words are the evidence. Your side tells it
   whether you are checking ("let me video call you first") or complying ("the OTP is..."). Sounding as if you
   know the caller never lowers the risk: voices are cloned, and "this is my new number" is how the scam starts.
5. **"Someone you know, on a new number" gets a check, not an alarm.** A relative or friend asking for money in a
   hurry uses the same words as the scam. So, unless the caller also threatens, claims authority, asks for a code or
   an app, or keeps you on the line, ScamBreaker keeps the risk at medium, shows "Check who is calling", and says
   once, without putting anyone on hold: "Before you send any money, call them back on the number you have saved,
   or video call them." If you are already checking, it only shows the card.
6. **Nothing is kept from the call.** Only labels such as `THREAT` with a time, saved after the warning so a
   database write never delays it, and deleted after 7 days. See [docs/PRIVACY.md](docs/PRIVACY.md).
7. **Your family's calls stay private.** By default only unknown numbers are protected. Saved contacts are not
   listened to, unless they were saved in the last week (scammers ask you to save their number). The phone decides
   from its own contacts, which are never sent to the server, and "Protect this call" turns it on mid-call.
8. **Never protected in name only.** If the Gemini stream drops, you see "Protection paused" while it reconnects,
   and "Protection is off" if it cannot. The call itself always goes on.

## Results

Gemini Live (`gemini-3.8-live`, asia-south1). Every call is streamed in real time from its recording; 36 labelled
calls (21 scams, 15 genuine; English, Hindi, Tamil, Hinglish), **each run three times** (6 Dec 2026):

| | Result |
|---|---|
| Scam calls where the user heard the warning | **63 of 63** (100% in each run), including 4 adversarial scams that tell the AI to stand down, pose as ScamBreaker, or use no scam keywords |
| Genuine calls where it spoke wrongly | **2 of 45**, both the same call: a cousin urgently asking for UPI money "and don't tell mum and dad". On content alone it is a relative-in-trouble scam; what makes it genuine is that he is a saved contact, and with the default setting a saved contact's call is not listened to at all |
| Genuine calls with an on-screen warning only | 4 of 45 |
| Kind of scam named correctly | 84% (the misses are mostly RBI calls named as account-block scams) |
| End of the decisive sentence → decision to speak | **1.26 s** typical, 1.70 s at p95 |
| Sentence that triggered the warning → Gemini's judgement (its end-of-speech pause + thinking) | 1.26 s typical, 1.66 s at p95; our rules and audio gate add under 1 ms after it |
| Warned before the scripted labels even call for it | 24 of 63 calls: Gemini saw where the call was heading |

On a noisy phone line (crowd noise, 8 kHz phone band, 1% packet loss; 10 calls, one run each):

| Speech-to-noise | Warning on scams | Spoken false alarms |
|---|---|---|
| 20 dB (quiet room) | 6 / 6 | 0 / 4 |
| 10 dB (street) | 6 / 6 | 0 / 4 |
| 5 dB (market, bus) | 5 / 6 | 0 / 4 |

The last two hops, server → phone and phone → speaker, depend on the network and the handset; each live call
measures them and shows them in its call summary. In loud noise Gemini hears fewer sentence ends, so it judges the
call less often; detecting them ourselves is the next step ([docs/LATENCY.md](docs/LATENCY.md), [MILESTONES.md](MILESTONES.md) M9). Privacy:
`verify_zero_storage.py` passes, and fails as it should when a leak is planted.

All test calls are synthetic: scripts we wrote, spoken by text-to-speech. These numbers show the design works; they
do not prove real-world accuracy.

## Run it

Needs Python 3.11, Node 20+, and for Gemini a Google Cloud project with Vertex AI
([setup guide](ScamBreaker_GCP_Firebase_Setup.md)). With no cloud at all, the scripted guardian runs every test and
the demo.

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements-dev.txt
copy .env.example .env                        # then fill in your project; no keys needed (ADC)
gcloud auth application-default login         # only for Gemini, TTS and Firestore

.\.venv\Scripts\python -m pytest              # all offline tests; -m cloud for the real Gemini ones
.\.venv\Scripts\python -m uvicorn server.main:app --port 8080
cd web; npm install; npm run dev              # http://localhost:5173
```

| What | Command |
|---|---|
| Check test coverage | `python -m coverage run --branch --source=server -m pytest` then `python -m coverage report` (100% of lines) |
| Run the Firestore tests on the emulator | start `firebase emulators:start --only firestore`, then set `FIRESTORE_EMULATOR_HOST=localhost:8081` and run `pytest` |
| Prove nothing is kept | `python scripts/verify_zero_storage.py` (add `--plant-leak` to watch it catch a leak) |
| Measure the guardian | `python scripts/run_live_eval.py --runs 3` (uses Gemini credits) |
| ...on a noisy phone line | `python scripts/run_live_eval.py --noise babble --snr 10 --phone-line --loss 0.01` |
| Make the test recordings | `python scripts/synthesize_scenarios.py --run` (Cloud Text-to-Speech) |
| Check the cloud setup | `python scripts/check_gcp.py` |
| Deploy | `gcloud builds submit --config infra/cloudbuild.yaml .` then `firebase deploy --only hosting` |

The demo walk-through is in [docs/DEMO_GUIDE.md](docs/DEMO_GUIDE.md).

## Three ways to try it (in the app)
- **Live call:** two phones. One protected user, one caller who joins with a 6-digit code. This is the real
  thing: the caller speaks, and Gemini listens.
- **Recordings:** 36 labelled calls, 21 scams and 15 genuine, in four languages, played into the real pipeline.
- **This phone's mic:** speak a scam script yourself; the phone plays the caller.

## Layout
```
server/   bridge.py (routing, audio gate, hold)   guardian_agent.py (Gemini Live via ADK; prompt; scripted stand-in)
          risk_engine.py (the rules)   tools.py (warning, alerts, report)   live_call.py   main.py (API, sockets)
          repository.py (Firestore / in-memory)   metrics.py (per-hop timing)   logging_filter.py (redaction)
scripts/  run_live_eval.py   call_conditions.py (noise, phone line, packet loss)   verify_zero_storage.py
tests/    scenarios.json (36 labelled calls)   fixtures/ (synthetic audio, git-ignored)   321 offline tests, 12 on the Firestore emulator, 3 on live Gemini
web/      React app: live call, recordings, mic; warning card, family alert, privacy dashboard, 1930 report;
          109 tests
infra/    Cloud Build, Firestore rules and TTL
```

## Limits, said plainly
- **Test calls:** synthetic voices and scripts, so far. Real recordings from volunteers, with consent, come next.
- **Call length:** a live call is capped at 10 minutes to protect credits. Real digital-arrest calls run for hours;
  long calls need a cheaper way to keep listening.
- **Servers:** one server instance, because live rooms are held in memory. Scaling out needs shared room state.
- **Languages:** Hindi, Tamil, English and Hinglish today. More languages need translated warnings, checked by
  native speakers.
- **Caller ID:** in the demo the caller types their number; a real phone gets it from the network. A scammer who
  spoofs a saved contact's number is not listened to; "Protect this call" is the way back, and "All calls" mode
  closes the gap at the cost of listening to family calls.
- **The web app** stands in for a phone app. A real Android app would screen calls itself; see the roadmap in
  [MILESTONES.md](MILESTONES.md).
