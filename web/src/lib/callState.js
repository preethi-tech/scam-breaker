import { levelFor } from "./events";
export const initialState = {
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
    flags: [],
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
function describe(e) {
    switch (e.type) {
        case "room": return `live room ${e.code} open; waiting for the caller`;
        case "started": return `started (${e.backend} guardian, ${e.input} input, ${e.language})`;
        case "notice": return `notice played${e.audio ? "" : " (text only, no recording)"}`;
        case "script_line": return `${e.speaker} line ${e.n}/${e.of}`;
        case "risk": return `risk ${e.score} (${e.level})${e.cooldown ? " cooldown" : ""}`;
        case "cue": return `cue ${e.cue_type} ${e.confidence}`;
        case "warning": return `silent warning at ${e.score}`;
        case "intervention": return `intervention ${e.state} (${e.language})`;
        case "alert": return `family alert sent; contacts: ${e.contacts.length}`;
        case "ended": return `ended: ${e.outcome}, max risk ${e.max_risk_score}, timing ${JSON.stringify(e.latency ?? {})}`;
        case "closed": return `closed; caller leg received ${JSON.stringify(e.mock_caller_received)}`;
        case "error": return `error: ${e.message}`;
    }
}
function lastCallerLine(lines) {
    for (let i = lines.length - 1; i >= 0; i--)
        if (lines[i].speaker === "caller")
            return lines[i].text;
    return null;
}
export function reducer(state, action) {
    if (action.type === "reset")
        return initialState;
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
                intervening: stopped ? false : state.intervening,
            };
        }
        case "cue": {
            const seconds = action.at !== undefined && state.startedAt !== null ? (action.at - state.startedAt) / 1000 : 0;
            const flag = { seconds, cue: action.cue_type, line: lastCallerLine(state.lines) };
            const repeat = state.flags.some((f) => f.cue === flag.cue);
            return { ...next, latestCue: action.cue_type, flags: repeat ? state.flags : [...state.flags, flag] };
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
    }
}
