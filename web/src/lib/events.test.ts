import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  CUE_INFO,
  FRAME_CALLER,
  FRAME_NUDGE,
  FRAME_USER,
  FRAME_WHISPER,
  SCAM_KINDS,
  cueLabel,
  levelFor,
  scamKindLabel,
} from "./events";

const server = (file: string): string => readFileSync(fileURLToPath(new URL(`../../../server/${file}`, import.meta.url)), "utf-8");
const sorted = (items: Iterable<string>): string[] => [...items].sort();

describe("what a sign means to the user", () => {
  it("explains every sign in plain words, with advice, and never quotes the call", () => {
    for (const [cue, info] of Object.entries(CUE_INFO)) {
      expect(info.label.length, cue).toBeGreaterThan(3);
      expect(info.advice.length, cue).toBeGreaterThan(20);
      expect(info.advice, cue).not.toMatch(/["“”]/);
    }
  });

  it("labels a known sign, and shows an unknown one as it is rather than hiding it", () => {
    expect(cueLabel("THREAT")).toBe("Threatened you");
    expect(cueLabel("SOMETHING_NEW")).toBe("SOMETHING_NEW");
  });
});

describe("naming the kind of scam", () => {
  it("adds the word scam to a known kind", () => {
    expect(scamKindLabel("digital_arrest")).toBe("digital arrest scam");
    expect(scamKindLabel("relative_emergency")).toBe("relative-in-trouble scam");
  });

  it.each([[null], ["other_scam"], ["none"], [""]])("says just scam for %s", (kind) => {
    expect(scamKindLabel(kind)).toBe("scam");
  });
});

describe("risk levels", () => {
  it.each([[-5, "low"], [0, "low"], [39, "low"], [40, "medium"], [74, "medium"], [75, "high"], [100, "high"], [250, "high"]])(
    "score %i is %s",
    (score, level) => expect(levelFor(score)).toBe(level),
  );
});

describe("the web app and the server agree", () => {
  it("explains exactly the signs the guardian can report", () => {
    const pressure = /PRESSURE_TACTICS = \(([^)]*)\)/.exec(server("risk_engine.py"))?.[1] ?? "";
    const harm = /HARM_REQUESTS = \(([^)]*)\)/.exec(server("risk_engine.py"))?.[1] ?? "";
    const serverCues = [...(pressure + harm).matchAll(/"(\w+)"/g)].map((m) => m[1]);
    expect(serverCues.length).toBe(9);
    expect(sorted(Object.keys(CUE_INFO))).toEqual(sorted(serverCues));
  });

  it("names exactly the kinds of scam the server names", () => {
    const block = /SCENARIO_NAMES = \{([\s\S]*?)\n\}/.exec(server("tools.py"))?.[1] ?? "";
    const serverKinds = [...block.matchAll(/"(\w+)":/g)].map((m) => m[1]);
    expect(serverKinds.length).toBeGreaterThan(5);
    expect(sorted(Object.keys(SCAM_KINDS))).toEqual(sorted(serverKinds));
    for (const kind of serverKinds) {
      const name = new RegExp(`"${kind}": "([^"]*)"`).exec(block)?.[1];
      expect(SCAM_KINDS[kind], kind).toBe(name);
    }
  });

  it("reads audio frames by the same tag numbers the server writes", () => {
    const tags = /FRAME_TAGS = \{([^}]*)\}/.exec(server("mock_call_streamer.py"))?.[1] ?? "";
    const byName = Object.fromEntries([...tags.matchAll(/(\w+): (\d+)/g)].map((m) => [m[1], Number(m[2])]));
    expect(byName).toMatchObject({ CALLER_AUDIO: FRAME_CALLER, WHISPER: FRAME_WHISPER, USER_AUDIO: FRAME_USER, NUDGE: FRAME_NUDGE });
  });

  it("uses the same risk thresholds as the server defaults", () => {
    const config = server("config.py");
    expect(/RISK_MEDIUM_THRESHOLD", "(\d+)"/.exec(config)?.[1]).toBe("40");
    expect(/RISK_HIGH_THRESHOLD", "(\d+)"/.exec(config)?.[1]).toBe("75");
    expect(levelFor(40)).toBe("medium");
    expect(levelFor(75)).toBe("high");
  });
});
