// Events the backend pushes on /ws/ui/{session_id}. Keep in step with server/tools.py and mock_call_streamer.py.
export type RiskLevel = "low" | "medium" | "high";

/** Milliseconds, from the first moment the caller's voice was heard. Only stages that happened are present. */
export interface Latency {
  first_cue_ms?: number; // voice starts -> first scam sign kept as evidence
  speak_ms?: number; // voice starts -> the rules decide to speak
  whisper_ms?: number; // decision -> first warning audio handed to the user's leg
  voice_ms?: number; // decision -> Gemini's own voice, after the recorded warning
  // Hops from the end of the decisive sentence to the user hearing the warning (server/metrics.py).
  sentence_to_assessment_ms?: number; // Gemini: end-of-speech detection plus its judgement
  assessment_to_decision_ms?: number; // the rules engine
  decision_to_send_ms?: number; // the server, until the warning leaves on the socket
  network_ms?: number; // server to this device, half the round trip
  device_ms?: number; // this device: playback queue plus audio output delay
  sentence_to_heard_ms?: number; // the sum
  cue_log_save_ms?: number; // saving the cue log, after the warning: not on the path
}

// audio/text: a scripted recording; mic: a live two-device call; solo_mic: one phone's mic; file: an upload.
export type InputMode = "audio" | "text" | "mic" | "solo_mic" | "file";

/**
 * starting: this phone chose to protect the call and the guardian is starting; not_protected: a saved contact, so
 * nobody is listening; paused: the guardian's stream died and it is reconnecting; off: it could not, for this call.
 */
export type Protection = "active" | "starting" | "not_protected" | "paused" | "off";

/** The guardian's judgement of the whole call so far. */
export type Verdict = "NORMAL" | "UNCLEAR" | "LIKELY_SCAM" | "SCAM";

export type UiEvent =
  | { type: "room"; code: string }
  | { type: "started"; session_id: string; scenario_id: string; backend: string; language: string; turns: number; input: InputMode }
  | { type: "notice"; text: string; audio: boolean }
  | { type: "script_line"; n: number; of: number; speaker: "caller" | "user"; text: string }
  | { type: "risk"; score: number; level: RiskLevel; cues: string[]; cooldown: boolean }
  | { type: "cue"; cue_type: string; confidence: number }
  | { type: "assessment"; verdict: Verdict; scenario: string; stage: string; confidence: number }
  | { type: "warning"; score: number }
  | { type: "check_first"; score: number; nudge: boolean } // someone familiar on a new number: call them back first
  | { type: "protection"; state: Protection }
  | { type: "incoming"; number: string | null }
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
export const FRAME_NUDGE = 5; // 24 kHz "call them back on their saved number first", user only, no hold

// What the caller's device is told in a live call: never risk, cues or alerts.
export type CallerEvent =
  | { type: "connected"; language: string }
  | { type: "hold" }
  | { type: "resumed" }
  | { type: "ended" }
  | { type: "error"; message: string };

/** What a detected cue means for the user. Built from the cue type only: no words from the call are shown. */
export const CUE_INFO: Record<string, { label: string; advice: string }> = {
  AUTHORITY_CLAIM: {
    label: "Claims to be an official",
    advice: "Police, government offices and banks never settle a case or ask for money over a call.",
  },
  THREAT: {
    label: "Threatened you",
    advice: "No one can arrest you, block your account or leak anything to force a payment by phone. Hang up.",
  },
  SECRECY_DEMAND: {
    label: "Asked you to keep it secret",
    advice: "Scammers keep you alone. Tell your family now.",
  },
  DONT_HANG_UP: {
    label: "Told you not to hang up",
    advice: "You can always hang up and call back on an official number.",
  },
  URGENCY: {
    label: "Rushing you",
    advice: "A real offer or official will give you time. Pressure to act in minutes is a warning sign.",
  },
  LURE: {
    label: "Offered a prize or easy money",
    advice: "Guaranteed returns, lotteries you never entered and paid task jobs are scams.",
  },
  MONEY_MOVEMENT: {
    label: "Asked you to send money",
    advice: "Never pay a fee, tax or deposit to receive money, and never move money during a call.",
  },
  CREDENTIAL_REQUEST: {
    label: "Asked for an OTP, PIN or card details",
    advice: "No bank or company ever asks for your OTP, PIN or CVV. You never need a PIN to receive money.",
  },
  REMOTE_ACCESS: {
    label: "Asked you to install an app or open a link",
    advice: "Never install an app, share your screen or open a link because a caller asked.",
  },
};

/** Names for the kinds of scam the guardian can recognise. Keep in step with SCENARIO_NAMES in server/tools.py. */
export const SCAM_KINDS: Record<string, string> = {
  digital_arrest: "digital arrest",
  investment: "investment",
  job_task: "part-time job",
  kyc_account: "KYC or account-block",
  lottery_prize: "lottery or prize",
  customer_care_refund: "fake customer care",
  sextortion: "sextortion",
  relative_emergency: "relative-in-trouble",
  sent_by_mistake: "'money sent by mistake'",
};

/** "digital arrest scam", or just "scam" when the kind is not one we name. */
export const scamKindLabel = (kind: string | null): string => (kind && SCAM_KINDS[kind] ? `${SCAM_KINDS[kind]} scam` : "scam");

export const cueLabel = (cue: string): string => CUE_INFO[cue]?.label ?? cue;

export function levelFor(score: number): RiskLevel {
  return score >= 75 ? "high" : score >= 40 ? "medium" : "low";
}
