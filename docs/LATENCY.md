# ScamBreaker latency: from the scam sentence to the warning in the user's ear

What happens between the moment the caller finishes the decisive sentence and the moment the protected user hears
the warning, hop by hop, with measured figures. Measured on 6 Dec 2026 with Gemini Live (`gemini-3.8-live`,
Vertex AI, asia-south1).

## The hops

| # | Hop | Where it is timed | What sets it |
|---|---|---|---|
| 1 | Sentence ends → Gemini's judgement arrives | `bridge` (last voiced chunk) → `tools.assess` | Gemini's end-of-speech pause (set to 250 ms) plus its judgement. Gemini does not expose the split |
| 2 | Judgement → rules decide | `tools.assess` → `speak_decision` | The rules engine, in memory |
| 3 | Decision → warning leaves the server | `speak_decision` → first warning frame sent on the socket | Opening the audio gate, putting the caller on hold, sending the recorded warning |
| 4 | Server → phone | half the round trip of the phone's receipt | The network |
| 5 | Phone receives → phone plays | reported by the phone (`device_ms`) | Web Audio scheduling and the handset's output latency |
| – | Saving the cue log | timed separately | Runs **after** the warning, so it never delays it |

All timing uses `time.perf_counter` (on Windows, `time.monotonic` only ticks every 15.6 ms). The figures are held in
memory for the call, are numbers only, and are cleared when the call ends. The call summary in the app shows every
hop for that call, and the total when all five are present.

## Measured on the labelled calls

36 labelled calls (21 scams, 15 genuine; English, Hindi, Tamil, Hinglish), streamed in real time from their
recordings, each run 3 times: 108 calls, no failed streams. The eval runs on the server, so hops 4 and 5 are not
part of it.

| Hop | p50 | p95 | n |
|---|---|---|---|
| 1. Sentence ends → the judgement that triggers the warning | 1.26 s | 1.66 s | 63 warnings |
| 2 + 3. Judgement → warning leaves the server | under 1 ms | under 1 ms | 63 warnings |
| End of the decisive sentence → decision to speak | 1.26 s | 1.70 s | 39 warnings |
| Caller starts speaking → decision to speak | 16.8 s | 24.0 s | 63 warnings |

- **Gemini is the whole of the server-side latency.** The rules, the gate and the hold add under a millisecond.
  The cue-log save to Firestore used to sit before the warning; it now runs after it. (The eval uses the in-memory
  store, so the save itself is timed only on deployed calls.)
- **24 of 63 warnings came before the decisive sentence** that the labels mark, because Gemini judged where the
  call was heading. Those are left out of the "decisive sentence" row, which would otherwise look shorter.
- **The recorded warning plays at once.** The gate sends a pre-recorded line in the user's language as soon as the
  rules say speak; Gemini's own calm sentence follows it.
- The 4 adversarial scams (telling the AI to stand down, posing as ScamBreaker, no scam keywords) had the same
  latency: 1.16 s p50, 1.50 s p95 for hop 1.

## On a noisy phone line

The same calls through a simulated phone line: crowd babble at a set speech-to-noise ratio, an 8 kHz phone band
(G.711 μ-law), and 1% of 20 ms packets lost. 10 calls (6 scams, 4 genuine), one run each.

| Speech-to-noise | Scams warned | Spoken false alarms | Judgements from Gemini |
|---|---|---|---|
| 20 dB (quiet room) | 6 / 6 | 0 / 4 | 30 |
| 10 dB (street) | 6 / 6 | 0 / 4 | 24 |
| 5 dB (market, bus) | 5 / 6 | 0 / 4 | 23 |

- **Noise does not make it warn wrongly; it makes it judge less often.** Constant noise hides the pauses between
  sentences, so Gemini detects fewer sentence ends and returns fewer judgements. At 5 dB one scam got a single
  judgement before the caller asked for money, and was never judged again.
- Hop 1 cannot be timed at 10 dB and below, for the same reason: the server's energy-based check finds no sentence
  end either.
- **Tried and dropped:** asking Gemini for a judgement after 6 s of caller audio with none. At 5 dB it got worse
  (4 of 6 instead of 5 of 6): Gemini answered 9 of 28 nudges, and the extra prompts disturbed its turn-taking.
- **Next:** detect speech ourselves (a voice-activity detector that copes with noise) and tell Gemini where each
  sentence ends, or clean the audio first.

## The user stopping the warning (barge-in)

- **Stop / Not a scam** closes the gate on the server and stops the warning already scheduled on the phone at once
  (`FramePlayer.stopWarning`).
- Tests cover: the user tapping Stop mid-warning, the caller talking through the warning (the warning still
  plays to the user, and nothing reaches the caller), and the hold ending cleanly afterwards
  (`tests/test_barge_in.py`).

## Measuring it yourself

```powershell
python scripts/run_live_eval.py --runs 3                                          # clean
python scripts/run_live_eval.py --noise babble --snr 5 --phone-line --loss 0.01   # noisy line
```

On a live two-phone call, the call summary shows every hop, including the network and the phone, for that call.

All test calls are synthetic: scripts we wrote, spoken by text-to-speech. Real voices on real lines will differ.
