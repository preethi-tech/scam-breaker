import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { initialState, type CallState } from "../lib/callState";
import { AlertCard, CallSummary, CueCards } from "./CallPanels";
import { formatClock } from "./ui";

vi.mock("../firebase", () => ({ getToken: () => null }));

const state = (patch: Partial<CallState> = {}): CallState => ({ ...initialState, ...patch });
const alertCard = (patch: Partial<CallState>, onProtect?: () => void) => renderToStaticMarkup(<AlertCard state={state(patch)} onProtect={onProtect} />);

describe("the alert card says one thing at a time", () => {
  it("is calm when nothing has been noticed", () => {
    expect(alertCard({})).toContain("Listening quietly. No warning signs so far.");
  });

  it("names the kind of scam and tells the user to hang up, with what is happening to the call", () => {
    const html = alertCard({ intervening: true, scamKind: "digital_arrest", mode: "call" });
    expect(html).toContain("This looks like a digital arrest scam");
    expect(html).toContain("You are safe. Hang up now.");
    expect(html).toContain("The call is on hold. Listen to the warning: the caller cannot hear it.");
  });

  it.each([
    ["recording", "The recording is on hold while the warning plays."],
    ["mic", "Your mic is paused so ScamBreaker does not hear itself."],
  ] as const)("explains the hold in %s mode", (mode, text) => {
    expect(alertCard({ intervening: true, mode })).toContain(text);
  });

  it("says just scam when the kind is not one it names", () => {
    expect(alertCard({ intervening: true, scamKind: null })).toContain("This looks like a scam");
  });

  it("asks to check who is calling, without an alarm, for someone you know on a new number", () => {
    const html = alertCard({ checking: true });
    expect(html).toContain("Check who is calling");
    expect(html).toContain("call them back on the number you have saved");
    expect(html).toContain("Never share an OTP.");
    expect(html).not.toContain("Hang up now");
  });

  it("shows the advice for the latest sign in a silent warning", () => {
    const html = alertCard({ warning: true, latestCue: "THREAT", scamKind: "digital_arrest" });
    expect(html).toContain("Possible digital arrest scam");
    expect(html).toContain("No one can arrest you");
    expect(html).toContain("Do not share codes or move money.");
  });

  it("copes with a sign it has no advice for", () => {
    const html = alertCard({ warning: true, latestCue: "SOMETHING_NEW" });
    expect(html).toContain("Possible scam");
    expect(html).toContain("Do not share codes or move money.");
  });

  it("puts the full warning above the check, and the check above a silent warning", () => {
    expect(alertCard({ intervening: true, checking: true, warning: true })).toContain("Hang up now");
    expect(alertCard({ checking: true, warning: true })).toContain("Check who is calling");
  });
});

describe("a call that is not being listened to", () => {
  const saved = { protection: "not_protected" as const, phase: "running" as const };

  it("says so, names the saved contact and offers to turn protection on", () => {
    const html = alertCard({ ...saved, caller: { number: "+919876543210", name: "Rohan", protect: false, reason: "saved_contact" } }, () => {});
    expect(html).toContain("Not listening");
    expect(html).toContain("Rohan is a saved contact");
    expect(html).toContain("Protect this call");
  });

  it("falls back to this caller, and offers nothing it cannot do", () => {
    const html = alertCard(saved);
    expect(html).toContain("This caller is a saved contact");
    expect(html).not.toContain("Protect this call");
  });

  it("shows protection starting", () => {
    expect(alertCard({ protection: "starting", phase: "running" })).toContain("Starting protection");
  });

  it.each([
    ["paused", "Protection paused", "ScamBreaker is reconnecting."],
    ["off", "Protection is off for this call", "cannot hear this call"],
  ] as const)("is honest when protection is %s", (protection, title, detail) => {
    const html = alertCard({ protection, phase: "running" });
    expect(html).toContain(title);
    expect(html).toContain(detail);
    expect(html).toContain("do not share codes or move money");
  });

  it("does not claim a protection problem once the call is over", () => {
    expect(alertCard({ protection: "off", phase: "ended" })).toContain("Listening quietly");
  });

  it("says warnings are paused after the user stops one", () => {
    expect(alertCard({ cooldown: true })).toContain("Warnings are paused for 3 minutes");
  });
});

describe("what ScamBreaker noticed", () => {
  it("shows nothing when nothing was noticed", () => {
    expect(renderToStaticMarkup(<CueCards cues={[]} />)).toBe("");
  });

  it("shows each sign with its advice, and promises no words from the call are shown", () => {
    const html = renderToStaticMarkup(<CueCards cues={["AUTHORITY_CLAIM", "URGENCY"]} />);
    expect(html).toContain("Claims to be an official");
    expect(html).toContain("Rushing you");
    expect(html).toContain("Pressure to act in minutes is a warning sign.");
    expect(html).toContain("No audio and no words from the call are kept or shown.");
  });

  it("keeps an unknown sign visible by its code", () => {
    expect(renderToStaticMarkup(<CueCards cues={["SOMETHING_NEW"]} />)).toContain("SOMETHING_NEW");
  });
});

describe("the call summary", () => {
  const summary = (patch: Partial<CallState>) =>
    renderToStaticMarkup(<CallSummary state={state({ phase: "ended", ...patch })} onFamily={() => {}} onReport={() => {}} onAgain={() => {}} />);

  it.each([
    ["clear", "No scam signs. ScamBreaker stayed silent."],
    ["warned", "Warning signs were shown."],
    ["intervened", "ScamBreaker stepped in and warned you aloud."],
    ["user_stopped", "You marked it as not a scam."],
    ["not_protected", "A saved contact: ScamBreaker did not listen to this call."],
    ["checked", "ScamBreaker asked you to check who was calling before paying."],
  ])("explains a %s call", (outcome, text) => {
    expect(summary({ outcome })).toContain(text);
  });

  it("says the call ended when the outcome is unknown or missing", () => {
    expect(summary({ outcome: "something_new" })).toContain("The call ended.");
    expect(summary({ outcome: null })).toContain("The call ended.");
  });

  it("gives next steps by how serious the call was", () => {
    const serious = summary({ outcome: "intervened" });
    expect(serious).toContain("What to do now");
    expect(serious).toContain("tel:1930");
    expect(summary({ outcome: "checked" })).toContain("Before you pay");
    expect(summary({ outcome: "checked" })).not.toContain("tel:1930");
    expect(summary({ outcome: "warned" })).toContain("Stay careful");
    expect(summary({ outcome: "clear" })).not.toContain("What to do now");
  });

  it("suggests adding someone to call when there is no one yet", () => {
    expect(summary({ outcome: "intervened" })).toContain("Add someone to tell under Privacy");
  });

  it("shows only the timings that were measured, in seconds or milliseconds", () => {
    const html = summary({ outcome: "intervened", maxScore: 90, latency: { first_cue_ms: 4500, network_ms: 16 } });
    expect(html).toContain("Highest risk: 90");
    expect(html).toContain("4.5 s");
    expect(html).toContain("16 ms");
    expect(html).not.toContain("Sentence ends");
  });

  it("only offers the family alert and the report when there is something to open", () => {
    // The real attribute: Tailwind's `disabled:opacity-40` class is on every button and must not count.
    const disabled = (html: string, label: string) => new RegExp(`<button[^>]*\\sdisabled=""[^>]*>${label}<`).test(html);
    const nothing = summary({ alert: null, sessionId: null });
    expect(disabled(nothing, "Family alert")).toBe(true);
    expect(disabled(nothing, "1930 report")).toBe(true);
    const something = summary({ alert: { alertId: "a", summary: "s", cueTypes: [], contacts: [] }, sessionId: "s1" });
    expect(disabled(something, "Family alert")).toBe(false);
    expect(disabled(something, "1930 report")).toBe(false);
    expect(disabled(something, "New test")).toBe(false);
  });
});

describe("the clock", () => {
  it.each([[0, "00:00"], [5, "00:05"], [59.9, "00:59"], [60, "01:00"], [754, "12:34"], [-3, "00:00"]])("%s s is %s", (seconds, text) => {
    expect(formatClock(seconds)).toBe(text);
  });
});
