import { levelFor, type Latency, type RiskLevel, type UiEvent } from "./events";

export interface AlertInfo {
  alertId: string;
  summary: string;
  cueTypes: string[];
  contacts: { name: string; phone: string }[];
}
export interface ScriptLine {
  n: number;
  speaker: "caller" | "user";
  text: string;
}
export interface CallState {
  phase: "idle" | "connecting" | "running" | "ended";
  sessionId: string | null;
  scenarioId: string | null;
  backend: string | null;
  input: "audio" | "text" | "mic" | null;
  roomCode: string | null; // live call: the code the caller's device joins with
  notice: string | null;
  score: number;
  level: RiskLevel;
  cues: string[];
  cooldown: boolean;
  warning: boolean;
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
  sessionId: null,
  scenarioId: null,
  backend: null,
  input: null,
  roomCode: null,
  notice: null,
  score: 0,
  level: "low",
  cues: [],
  cooldown: false,
  warning: false,
  intervening: false,
  alert: null,
  outcome: null,
  maxScore: 0,
  latency: null,
  lines: [],
  log: [],
  error: null,
};

export type Action = UiEvent | { type: "connecting"; sessionId: string; scenarioId: string; backend: string } | { type: "reset" };

function describe(e: UiEvent): string {
  switch (e.type) {
    case "room": return `live room ${e.code} open; waiting for the caller`;
    case "started":
      return e.input === "mic"
        ? `live call started (${e.backend} guardian, ${e.language})`
        : `call started (${e.backend} guardian, ${e.input} input, ${e.turns} turns)`;
    case "notice": return `notice played to both legs${e.audio ? "" : " (text only, no fixture)"}`;
    case "script_line": return `${e.speaker} line ${e.n}/${e.of}`;
    case "risk": return `risk ${e.score} (${e.level})${e.cooldown ? " cooldown" : ""}`;
    case "cue": return `cue ${e.cue_type} ${e.confidence}`;
    case "warning": return `silent warning at ${e.score}`;
    case "intervention": return `intervention ${e.state} (${e.language})`;
    case "alert": return `family alert sent; contacts: ${e.contacts.length}`;
    case "ended": return `call ended: ${e.outcome}, max risk ${e.max_risk_score}, timing ${JSON.stringify(e.latency ?? {})}`;
    case "closed": return `closed; caller leg received ${JSON.stringify(e.mock_caller_received)}`;
    case "error": return `error: ${e.message}`;
  }
}

export function reducer(state: CallState, action: Action): CallState {
  if (action.type === "reset") return initialState;
  if (action.type === "connecting") {
    return { ...initialState, phase: "connecting", sessionId: action.sessionId, scenarioId: action.scenarioId, backend: action.backend };
  }
  const next = { ...state, log: [...state.log, describe(action)] };
  switch (action.type) {
    case "room":
      return { ...next, roomCode: action.code };
    case "started":
      return { ...next, phase: "running", input: action.input };
    case "notice":
      return { ...next, notice: action.text };
    case "script_line":
      return { ...next, lines: [...state.lines, { n: action.n, speaker: action.speaker, text: action.text }] };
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
        intervening: stopped ? false : state.intervening,
      };
    }
    case "warning":
      return { ...next, warning: true };
    case "intervention":
      return { ...next, intervening: true, warning: false };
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
    case "cue":
      return next;
  }
}
