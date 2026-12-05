import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { CUE_INFO, cueLabel } from "../lib/events";
import { Button, Card, Icon } from "./ui";
const HOLD_TEXT = {
    call: "The call is on hold. Listen to the warning: the caller cannot hear it.",
    recording: "The recording is on hold while the warning plays.",
    mic: "The warning is playing. Your mic is paused so ScamBreaker does not hear itself.",
};
/** The one card that says what is happening now, in plain words. Built from cue types only. */
export function AlertCard({ state }) {
    const advice = state.latestCue ? CUE_INFO[state.latestCue]?.advice : null;
    if (state.intervening) {
        return (_jsx(Card, { tone: "red", children: _jsxs("div", { className: "flex gap-3", children: [_jsx(Icon, { name: "alert", className: "mt-1 h-8 w-8 shrink-0 text-red-400" }), _jsxs("div", { children: [_jsx("p", { className: "text-2xl font-bold text-red-300", children: "This is a scam pattern" }), _jsx("p", { className: "mt-1 text-lg font-semibold", children: "You are safe. Hang up now." }), _jsx("p", { className: "mt-1 text-slate-300", children: HOLD_TEXT[state.mode ?? "call"] })] })] }) }));
    }
    if (state.warning) {
        return (_jsx(Card, { tone: "amber", children: _jsxs("div", { className: "flex gap-3", children: [_jsx(Icon, { name: "alert", className: "mt-1 h-8 w-8 shrink-0 text-amber-300" }), _jsxs("div", { children: [_jsx("p", { className: "text-2xl font-bold text-amber-200", children: "Possible scam" }), advice && _jsx("p", { className: "mt-1 text-lg", children: advice }), _jsx("p", { className: "mt-1 text-slate-300", children: "Do not share codes or move money." })] })] }) }));
    }
    if (state.cooldown) {
        return _jsx(Card, { children: _jsx("p", { className: "text-lg", children: "Stopped. Warnings are paused for 3 minutes." }) });
    }
    return (_jsx(Card, { tone: "green", children: _jsxs("p", { className: "flex items-center gap-2 text-lg", children: [_jsx(Icon, { name: "check", className: "h-6 w-6 text-emerald-300" }), "Listening quietly. No warning signs so far."] }) }));
}
/** "What ScamBreaker noticed": one card per kind of sign. Never the words that were said. */
export function CueCards({ cues }) {
    if (cues.length === 0)
        return null;
    return (_jsxs("div", { children: [_jsx("h3", { className: "mb-2 text-sm font-semibold uppercase tracking-wide text-slate-400", children: "What ScamBreaker noticed" }), _jsx("ul", { className: "space-y-2", children: cues.map((cue) => (_jsxs("li", { className: "rounded-2xl border border-red-500/30 bg-red-500/10 px-4 py-3", children: [_jsx("p", { className: "font-semibold text-red-200", children: cueLabel(cue) }), _jsx("p", { className: "text-sm text-slate-300", children: CUE_INFO[cue]?.advice })] }, cue))) }), _jsx("p", { className: "mt-2 text-xs text-slate-500", children: "Signs only. No audio and no words from the call are kept or shown." })] }));
}
const OUTCOMES = {
    clear: "No scam signs. ScamBreaker stayed silent.",
    warned: "Warning signs were shown. The call never reached the level for a spoken warning.",
    intervened: "ScamBreaker stepped in and warned you aloud.",
    user_stopped: "You marked it as not a scam.",
};
const TIMING = [
    ["first_cue_ms", "Caller starts speaking → first sign"],
    ["speak_ms", "Caller starts speaking → decision to warn"],
    ["whisper_ms", "Decision → warning reaches you"],
    ["voice_ms", "Decision → Gemini's own voice"],
];
export function CallSummary({ state, onFamily, onReport, onAgain }) {
    const timing = TIMING.filter(([key]) => state.latency?.[key] !== undefined);
    return (_jsxs(Card, { children: [_jsx("p", { className: "text-sm uppercase tracking-wide text-slate-400", children: "Call summary" }), _jsx("p", { className: "mt-1 text-lg font-semibold", children: OUTCOMES[state.outcome ?? ""] ?? "The call ended." }), _jsxs("p", { className: "text-slate-300", children: ["Highest risk: ", state.maxScore] }), timing.length > 0 && (_jsx("dl", { className: "mt-3 grid grid-cols-[1fr_auto] gap-x-3 gap-y-1 text-sm text-slate-300", children: timing.map(([key, label]) => (_jsxs("div", { className: "contents", children: [_jsx("dt", { children: label }), _jsxs("dd", { className: "text-right font-mono text-white", children: [((state.latency?.[key] ?? 0) / 1000).toFixed(1), " s"] })] }, key))) })), _jsxs("div", { className: "mt-4 grid grid-cols-2 gap-2", children: [_jsx(Button, { onClick: onFamily, disabled: !state.alert, children: "Family alert" }), _jsx(Button, { onClick: onReport, disabled: !state.sessionId, children: "1930 report" }), _jsx(Button, { tone: "light", className: "col-span-2", onClick: onAgain, children: "New test" })] })] }));
}
