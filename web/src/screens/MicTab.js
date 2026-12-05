import { Fragment as _Fragment, jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useState } from "react";
import { Banner } from "../components/Banner";
import { AlertCard, CallSummary, CueCards } from "../components/CallPanels";
import { RiskMeter } from "../components/RiskMeter";
import { Button, Card, Icon, LanguagePicker, LevelBars, formatClock } from "../components/ui";
import { useElapsed } from "./shared";
const TRY_SAYING = [
    "“I am calling from the CBI. There is an arrest warrant in your name. Do not tell your family.”",
    "“You are guaranteed thirty percent a month. Only ten minutes left: install our app and send fifty thousand.”",
    "“Your account closes in half an hour. Tell me the OTP you just received.”",
];
/** One phone, no call: speak like a scam caller and ScamBreaker listens through this phone's mic. */
export function MicTab({ controls, backend, summary }) {
    const [language, setLanguage] = useState("en");
    const { state, level, muted } = controls;
    const active = state.mode === "mic" && state.phase !== "idle";
    const listening = active && state.phase === "running";
    const elapsed = useElapsed(listening ? state.startedAt : null);
    return (_jsxs("div", { className: "space-y-4", children: [_jsxs("div", { children: [_jsx("h1", { className: "text-3xl font-bold", children: "Live microphone" }), _jsx("p", { className: "text-slate-400", children: "No call needed. Speak like a scam caller; ScamBreaker listens through this phone." })] }), state.error && active && _jsx(Banner, { tone: "red", title: "Problem", children: state.error }), _jsxs("div", { className: "flex flex-col items-center gap-3 py-2", children: [_jsx("button", { "aria-label": listening ? "Stop listening" : "Start listening", disabled: active && !listening && state.phase !== "ended", onClick: () => (listening ? controls.send("hangup") : controls.startMic(language, backend)), className: `grid h-40 w-40 place-items-center rounded-full bg-gradient-to-br from-blue-600 to-fuchsia-600 shadow-[0_0_60px_rgba(139,92,246,0.45)] transition active:scale-95 ${listening ? "ring-8 ring-violet-500/30" : ""}`, style: listening ? { boxShadow: `0 0 ${40 + level * 120}px rgba(139,92,246,${0.4 + level * 0.5})` } : undefined, children: _jsx(Icon, { name: listening ? "mic" : "mic", className: "h-16 w-16 text-white" }) }), listening ? (_jsxs("div", { className: "flex items-center gap-2 text-sky-300", children: [_jsx(LevelBars, { level: muted ? 0 : level, bars: 5 }), _jsxs("span", { className: "text-lg", children: ["Listening \u00B7 ", formatClock(elapsed)] })] })) : active && state.phase === "connecting" ? (_jsx("p", { className: "text-slate-300", children: "Starting\u2026" })) : (_jsx("p", { className: "text-slate-300", children: "Tap to start listening" }))] }), !active && (_jsxs(Card, { className: "space-y-3", children: [_jsx(LanguagePicker, { value: language, onChange: setLanguage }), _jsxs("div", { children: [_jsx("p", { className: "text-sm font-semibold uppercase tracking-wide text-slate-400", children: "Try saying" }), _jsx("ul", { className: "mt-1 space-y-1 text-slate-300", children: TRY_SAYING.map((line) => _jsx("li", { children: line }, line)) }), _jsx("p", { className: "mt-2 text-xs text-slate-500", children: "Speak in English, Hindi or Tamil, or mix them. Nothing you say is stored." })] })] })), active && state.phase !== "connecting" && (_jsxs(_Fragment, { children: [_jsx(RiskMeter, { score: state.score, level: state.level }), state.phase !== "ended" && _jsx(AlertCard, { state: state }), _jsx(CueCards, { cues: state.cues })] })), listening && (_jsxs("div", { className: "grid grid-cols-2 gap-2", children: [_jsx(Button, { onClick: () => controls.send("not_a_scam"), children: "Not a scam" }), _jsx(Button, { tone: "light", onClick: () => controls.send("hangup"), children: _jsxs("span", { className: "inline-flex items-center gap-2", children: [_jsx(Icon, { name: "stop", className: "h-4 w-4" }), "Stop listening"] }) })] })), active && state.phase === "ended" && _jsx(CallSummary, { state: state, ...summary })] }));
}
