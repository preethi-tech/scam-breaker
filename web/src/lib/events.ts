// Events the backend pushes on /ws/ui/{session_id}. Keep in step with server/tools.py and mock_call_streamer.py.
export type RiskLevel = "low" | "medium" | "high";

/** Milliseconds, from the first moment the caller's voice was heard. Only stages that happened are present. */
export interface Latency {
  first_cue_ms?: number; // voice starts -> first scam cue reported
  speak_ms?: number; // voice starts -> the rules decide to speak
  whisper_ms?: number; // decision -> first whispered sound reaches the user
  voice_ms?: number; // decision -> Gemini's own voice, after the recorded warning
}

export type UiEvent =
  | { type: "room"; code: string }
  | { type: "started"; session_id: string; scenario_id: string; backend: string; language: string; turns: number; input: "audio" | "text" | "mic" }
  | { type: "notice"; text: string; audio: boolean }
  | { type: "script_line"; n: number; of: number; speaker: "caller" | "user"; text: string }
  | { type: "risk"; score: number; level: RiskLevel; cues: string[]; cooldown: boolean }
  | { type: "cue"; cue_type: string; confidence: number }
  | { type: "warning"; score: number }
  | { type: "intervention"; state: string; language: string }
  | { type: "alert"; alert_id: string; summary: string; cue_types: string[]; contacts: { name: string; phone: string }[] }
  | { type: "ended"; outcome: string; max_risk_score: number; latency?: Latency }
  | { type: "closed"; mock_caller_received: Record<string, number> }
  | { type: "error"; message: string };

// First byte of every binary frame; the rest is 16-bit little-endian mono PCM.
export const FRAME_CALLER = 1; // 16 kHz caller audio
export const FRAME_WHISPER = 2; // 24 kHz model audio, user only
export const FRAME_NOTICE = 3; // 16 kHz "protection is active" notice
export const FRAME_USER = 4; // 16 kHz protected user's voice, sent to the caller's device in a live call

// What the caller's device is told in a live call: never risk, cues or alerts.
export type CallerEvent =
  | { type: "connected"; language: string }
  | { type: "hold" }
  | { type: "resumed" }
  | { type: "ended" }
  | { type: "error"; message: string };

export const CUE_LABELS: Record<string, string> = {
  AUTHORITY_CLAIM: "Claims authority",
  ARREST_THREAT: "Arrest threat",
  SECRECY_DEMAND: "Demands secrecy",
  DONT_HANG_UP: "Don't hang up",
  MONEY_MOVEMENT: "Money transfer",
};

export function levelFor(score: number): RiskLevel {
  return score >= 75 ? "high" : score >= 40 ? "medium" : "low";
}
