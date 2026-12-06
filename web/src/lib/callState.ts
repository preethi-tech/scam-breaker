import {
  levelFor,
  SCAM_KINDS,
  type InputMode,
  type Latency,
  type Protection,
  type RiskLevel,
  type UiEvent,
  type Verdict,
} from "./events";
import type { Screening } from "./protection";

/** Which tab started the test: the live two-device call, a recording, or the phone's own mic. */
export type TestMode = "call" | "recording" | "mic";

export interface AlertInfo {
  alertId: string;
  summary: string;
  cueTypes: string[];
  contacts: { name: string; phone: string }[];
}
export interface ScriptLine {
  n: number;
  of: number;
  speaker: "caller" | "user";
  text: string;
}
/** A moment the guardian flagged. `line` is the scripted test line, only for synthetic recordings. */
export interface Flag {
  seconds: number;
  cue: string;
  line: string | null;
}
export interface CallState {
  phase: "idle" | "connecting" | "running" | "ended";
  mode: TestMode | null;
  sessionId: string | null;
  scenarioId: string | null;
  backend: string | null;
  input: InputMode | null;
  roomCode: string | null; // live call: the code the caller's device joins with
  startedAt: number | null; // ms, when the call started on this device
  notice: string | null;
  score: number;
  level: RiskLevel;
  cues: string[];
  latestCue: string | null;
  verdict: Verdict | null; // the guardian's latest judgement of the whole call
  scamKind: string | null; // the latest kind of scam it named, kept until the user stops the alert
  protection: Protection;
  caller: Screening | null; // live call: who is calling and whether this phone chose to protect the call
  flags: Flag[];
  cooldown: boolean;
  warning: boolean;
  checking: boolean; // "someone you know, on a new number": call them back first
  intervening: boolean;
  alert: AlertInfo | null;
  outcome: string | null;
  maxScore: number;
  latency: Latency | null;
  lines: ScriptLine[];
  log: string[];
  error: string | null;
}

export const initialState: CallState = {
  phase: "idle",
  mode: null,
  sessionId: null,
  scenarioId: null,
  backend: null,
  input: null,
  roomCode: null,
  startedAt: null,
  notice: null,
  score: 0,
  level: "low",
  cues: [],
  latestCue: null,
  verdict: null,
  scamKind: null,
  protection: "active",
  caller: null,
  flags: [],
  cooldown: false,
  warning: false,
  checking: false,
  intervening: false,
  alert: null,
  outcome: null,
  maxScore: 0,
  latency: null,
  lines: [],
  log: [],
  error: null,
};

/** `at` is when this device received the event (ms); the reducer itself never reads the clock. */
export type Action =
  | (UiEvent & { at?: number })
  | { type: "connecting"; mode: TestMode; sessionId: string; scenarioId: string; backend: string }
  | { type: "screened"; screening: Screening }
  | { type: "reset" };

function describe(e: UiEvent): string {
  switch (e.type) {
    case "room": return `live room ${e.code} open; waiting for the caller`;
    case "started": return `started (${e.backend} guardian, ${e.input} input, ${e.language})`;
    case "notice": return `notice played${e.audio ? "" : " (text only, no recording)"}`;
    case "script_line": return `${e.speaker} line ${e.n}/${e.of}`;
    case "risk": return `risk ${e.score} (${e.level})${e.cooldown ? " cooldown" : ""}`;
    case "cue": return `cue ${e.cue_type} ${e.confidence}`;
    case "assessment": return `assessed ${e.verdict}, ${e.scenario}, ${e.stage} stage (${e.confidence})`;
    case "warning": return `silent warning at ${e.score}`;
    case "check_first": return `check first at ${e.score}${e.nudge ? ", spoken nudge" : ""}`;
    case "protection": return `protection ${e.state}`;
    case "incoming": return `incoming call, ${e.number ? "with" : "without"} caller ID`;
    case "intervention": return `intervention ${e.state} (${e.language})`;
    case "alert": return `family alert sent; contacts: ${e.contacts.length}`;
    case "ended": return `ended: ${e.outcome}, max risk ${e.max_risk_score}, timing ${JSON.stringify(e.latency ?? {})}`;
    case "closed": return `closed; caller leg received ${JSON.stringify(e.mock_caller_received)}`;
    case "error": return `error: ${e.message}`;
  }
}

function lastCallerLine(lines: ScriptLine[]): string | null {
  for (let i = lines.length - 1; i >= 0; i--) if (lines[i].speaker === "caller") return lines[i].text;
  return null;
}

export function reducer(state: CallState, action: Action): CallState {
  if (action.type === "reset") return initialState;
  if (action.type === "screened") {
    const { screening } = action;
    const protection = screening.protect ? "starting" : "not_protected";
    return { ...state, caller: screening, protection, log: [...state.log, `screened: ${screening.reason}`] };
  }
  if (action.type === "connecting") {
    const { mode, sessionId, scenarioId, backend } = action;
    return { ...initialState, phase: "connecting", mode, sessionId, scenarioId, backend };
  }
  const next = { ...state, log: [...state.log, describe(action)] };
  switch (action.type) {
    case "room":
      return { ...next, roomCode: action.code };
    case "started":
      return { ...next, phase: "running", input: action.input, startedAt: action.at ?? null };
    case "notice":
      return { ...next, notice: action.text };
    case "script_line":
      return { ...next, lines: [...state.lines, { n: action.n, of: action.of, speaker: action.speaker, text: action.text }] };
    case "risk": {
      // A reset starts the cooldown: the warning and the intervention are over, so the screen returns to calm.
      const stopped = action.cooldown && action.score === 0;
      return {
        ...next,
        score: action.score,
        level: levelFor(action.score),
        cues: action.cues,
        cooldown: action.cooldown,
        maxScore: Math.max(state.maxScore, action.score),
        warning: stopped ? false : state.warning,
        checking: stopped ? false : state.checking,
        intervening: stopped ? false : state.intervening,
        verdict: stopped ? null : state.verdict,
        scamKind: stopped ? null : state.scamKind,
      };
    }
    case "cue": {
      const seconds = action.at !== undefined && state.startedAt !== null ? (action.at - state.startedAt) / 1000 : 0;
      const flag = { seconds, cue: action.cue_type, line: lastCallerLine(state.lines) };
      const repeat = state.flags.some((f) => f.cue === flag.cue);
      return { ...next, latestCue: action.cue_type, flags: repeat ? state.flags : [...state.flags, flag] };
    }
    case "assessment": {
      const named = action.verdict !== "NORMAL" && action.scenario in SCAM_KINDS;
      return { ...next, verdict: action.verdict, scamKind: named ? action.scenario : state.scamKind };
    }
    case "warning":
      return { ...next, warning: true };
    case "check_first":
      return { ...next, checking: true };
    case "protection":
      return { ...next, protection: action.state };
    case "incoming":
      return next; // the phone screens the number (useCall) and dispatches "screened"
    case "intervention":
      return { ...next, intervening: true, warning: false, checking: false };
    case "alert":
      return { ...next, alert: { alertId: action.alert_id, summary: action.summary, cueTypes: action.cue_types, contacts: action.contacts } };
    case "ended":
      return {
        ...next,
        outcome: action.outcome,
        maxScore: Math.max(state.maxScore, action.max_risk_score),
        latency: action.latency ?? null,
        intervening: false,
      };
    case "closed":
      return { ...next, phase: "ended" };
    case "error":
      return { ...next, error: action.message };
  }
}
