import { describe, expect, it } from "vitest";
import { initialState, reducer, type Action, type CallState } from "./callState";
import { levelFor, type UiEvent } from "./events";

const run = (events: Action[], from: CallState = initialState) => events.reduce(reducer, from);
const risk = (score: number, cooldown = false): UiEvent => ({ type: "risk", score, level: levelFor(score), cues: [], cooldown });

describe("risk level colours match the server thresholds", () => {
  it.each([[0, "low"], [39, "low"], [40, "medium"], [74, "medium"], [75, "high"], [100, "high"]])("%i -> %s", (score, level) => {
    expect(levelFor(score)).toBe(level);
  });
});

describe("call state", () => {
  it("shows a warning, then switches to the intervention", () => {
    const warned = run([risk(55), { type: "warning", score: 55 }]);
    expect(warned.warning && !warned.intervening).toBe(true);
    const intervened = run([risk(85), { type: "intervention", state: "started", language: "en" }], warned);
    expect(intervened.intervening).toBe(true);
    expect(intervened.warning).toBe(false);
  });

  it("shows the live room code until the caller joins", () => {
    const waiting = reducer(
      reducer(initialState, { type: "connecting", mode: "call", sessionId: "s", scenarioId: "live", backend: "gemini" }),
      { type: "room", code: "123456" },
    );
    expect([waiting.phase, waiting.roomCode]).toEqual(["connecting", "123456"]);
    const started: UiEvent = { type: "started", session_id: "s", scenario_id: "live", backend: "gemini", language: "en", turns: 0, input: "mic" };
    const live = reducer(waiting, started);
    expect([live.phase, live.input]).toEqual(["running", "mic"]);
  });

  it("returns to calm when the user stops the call", () => {
    const hot = run([risk(90), { type: "intervention", state: "started", language: "en" }]);
    const stopped = run([risk(0, true)], hot);
    expect(stopped.intervening).toBe(false);
    expect(stopped.warning).toBe(false);
    expect(stopped.cooldown).toBe(true);
    expect(stopped.maxScore).toBe(90);
  });

  it("keeps the family alert and finishes the call", () => {
    const done = run([
      { type: "alert", alert_id: "a1", summary: "Possible scam call.", cue_types: ["THREAT"], contacts: [] },
      { type: "ended", outcome: "intervened", max_risk_score: 100 },
      { type: "closed", mock_caller_received: {} },
    ]);
    expect(done.phase).toBe("ended");
    expect(done.alert?.alertId).toBe("a1");
    expect(done.outcome).toBe("intervened");
    expect(done.maxScore).toBe(100);
  });

  it("starts clean for each new call", () => {
    const old = run([risk(80), { type: "warning", score: 80 }]);
    const fresh = reducer(old, { type: "connecting", mode: "recording", sessionId: "s2", scenarioId: "x", backend: "scripted" });
    expect(fresh.score).toBe(0);
    expect(fresh.warning).toBe(false);
    expect(fresh.phase).toBe("connecting");
  });
});

describe("the guardian's assessment", () => {
  it("names the kind of scam and keeps it while the verdict changes, until the user stops the alert", () => {
    const named = run([
      { type: "assessment", verdict: "LIKELY_SCAM", scenario: "digital_arrest", stage: "pretext", confidence: 0.8 },
      { type: "assessment", verdict: "SCAM", scenario: "other_scam", stage: "pressure", confidence: 0.9 },
    ]);
    expect(named.verdict).toBe("SCAM");
    expect(named.scamKind).toBe("digital_arrest");
    const stopped = reducer(named, { type: "risk", score: 0, level: "low", cues: [], cooldown: true });
    expect(stopped.scamKind).toBeNull();
    expect(stopped.verdict).toBeNull();
  });

  it("keeps no scam type from a call judged normal", () => {
    const state = run([{ type: "assessment", verdict: "NORMAL", scenario: "digital_arrest", stage: "opening", confidence: 0.9 }]);
    expect(state.scamKind).toBeNull();
  });
});

describe("protection", () => {
  it("tells the user when protection pauses and when it is back", () => {
    const paused = run([{ type: "protection", state: "paused" }]);
    expect(paused.protection).toBe("paused");
    expect(reducer(paused, { type: "protection", state: "active" }).protection).toBe("active");
  });
});

describe("flagged moments", () => {
  it("records when each kind of sign was first heard, with the scripted line when there is one", () => {
    const start = reducer(initialState, { type: "connecting", mode: "recording", sessionId: "s", scenarioId: "x", backend: "scripted" });
    const state = run(
      [
        { type: "started", session_id: "s", scenario_id: "x", backend: "scripted", language: "en", turns: 4, input: "audio", at: 1_000 },
        { type: "script_line", n: 1, of: 4, speaker: "caller", text: "This is CBI." },
        { type: "cue", cue_type: "AUTHORITY_CLAIM", confidence: 0.9, at: 4_500 },
        { type: "cue", cue_type: "AUTHORITY_CLAIM", confidence: 0.9, at: 6_000 },
      ],
      start,
    );
    expect(state.flags).toEqual([{ seconds: 3.5, cue: "AUTHORITY_CLAIM", line: "This is CBI." }]);
    expect(state.latestCue).toBe("AUTHORITY_CLAIM");
  });

  it("has no line for live audio, where no words are ever shown", () => {
    const state = run([
      { type: "started", session_id: "s", scenario_id: "mic", backend: "gemini", language: "en", turns: 0, input: "solo_mic", at: 0 },
      { type: "cue", cue_type: "MONEY_MOVEMENT", confidence: 0.8, at: 2_000 },
    ]);
    expect(state.flags[0].line).toBeNull();
  });
});

describe("protection choice on a live call", () => {
  it("shows a saved contact as not protected, then starting and active once the user asks", () => {
    const screened = run([
      { type: "incoming", number: "+919876543210" },
      { type: "screened", screening: { number: "+919876543210", name: "Rohan", protect: false, reason: "saved_contact" } },
    ]);
    expect([screened.protection, screened.caller?.name]).toEqual(["not_protected", "Rohan"]);
    const asked = run([{ type: "protection", state: "starting" }, { type: "protection", state: "active" }], screened);
    expect(asked.protection).toBe("active");
  });

  it("starts protection for an unknown number", () => {
    const screened = run([{ type: "screened", screening: { number: null, name: null, protect: true, reason: "no_caller_id" } }]);
    expect(screened.protection).toBe("starting");
  });
});

describe("check first", () => {
  it("shows the check card, gives way to a full intervention, and clears on Stop", () => {
    const checking = run([risk(55), { type: "check_first", score: 55, nudge: true }]);
    expect(checking.checking).toBe(true);
    const escalated = run([risk(90), { type: "intervention", state: "started", language: "hi" }], checking);
    expect([escalated.checking, escalated.intervening]).toEqual([false, true]);
    expect(run([risk(0, true)], checking).checking).toBe(false);
  });
});
