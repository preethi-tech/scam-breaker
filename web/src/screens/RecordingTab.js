import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { cueLabel } from "../lib/events";
import { decodeRecording, MAX_RECORDING_SECONDS } from "../lib/file";
import { Banner } from "../components/Banner";
import { AlertCard, CallSummary, CueCards } from "../components/CallPanels";
import { RiskMeter } from "../components/RiskMeter";
import { Button, Card, Icon, LANGUAGES, LanguagePicker, RoundButton, formatClock } from "../components/ui";
import { useElapsed } from "./shared";
const FEATURED = ["scam_digital_arrest_cbi", "scam_customs_parcel", "genuine_bank_fraud_desk", "genuine_courier_otp"];
const LANGUAGE_NAMES = { en: "English", hi: "Hindi", ta: "Tamil", hinglish: "Hinglish" };
/** Play a synthetic test call, or the user's own recording, as the caller. */
export function RecordingTab({ controls, backend, pace, summary }) {
    const [scenarios, setScenarios] = useState([]);
    const [showAll, setShowAll] = useState(false);
    const [choice, setChoice] = useState({ kind: "scenario", id: FEATURED[0] });
    const [language, setLanguage] = useState("en");
    const [decoding, setDecoding] = useState(false);
    const [fileError, setFileError] = useState(null);
    const [loadError, setLoadError] = useState(null);
    const fileInput = useRef(null);
    const { state } = controls;
    useEffect(() => {
        api.scenarios().then(setScenarios).catch(() => setLoadError("Cannot reach the backend."));
    }, []);
    if (state.mode === "recording" && state.phase !== "idle") {
        const title = choice.kind === "file" ? choice.recording.name : scenarios.find((s) => s.id === choice.id)?.note ?? choice.id;
        return _jsx(PlayingRecording, { controls: controls, title: title, choice: choice, summary: summary });
    }
    const listed = showAll ? scenarios : FEATURED.map((id) => scenarios.find((s) => s.id === id)).filter((s) => !!s);
    const pick = async (file) => {
        if (!file)
            return;
        setFileError(null);
        setDecoding(true);
        try {
            setChoice({ kind: "file", recording: await decodeRecording(file) });
        }
        catch (error) {
            setFileError(error instanceof Error ? error.message : "this file could not be read as audio");
        }
        finally {
            setDecoding(false);
        }
    };
    const play = () => {
        if (choice.kind === "file")
            controls.startRecording(choice.recording, language, backend);
        else
            controls.startScenario(choice.id, backend, pace);
    };
    return (_jsxs("div", { className: "space-y-4", children: [_jsxs("div", { children: [_jsx("h1", { className: "text-3xl font-bold", children: "Recordings" }), _jsx("p", { className: "text-slate-400", children: "Play a call as the caller. ScamBreaker listens exactly as it would on a real call." })] }), loadError && _jsx(Banner, { tone: "red", title: loadError }), _jsxs(Card, { className: "space-y-2", children: [_jsx("h2", { className: "text-sm font-semibold uppercase tracking-wide text-slate-400", children: "Test calls (synthetic voices)" }), _jsx("ul", { className: "space-y-2", children: listed.map((s) => {
                            const selected = choice.kind === "scenario" && choice.id === s.id;
                            return (_jsx("li", { children: _jsxs("button", { onClick: () => setChoice({ kind: "scenario", id: s.id }), "aria-pressed": selected, className: `flex w-full items-center gap-3 rounded-2xl border px-3 py-3 text-left ${selected ? "border-sky-400 bg-sky-400/10" : "border-white/10"}`, children: [_jsx("span", { className: `rounded-full px-2 py-0.5 text-xs font-bold ${s.label === "scam" ? "bg-red-500/20 text-red-300" : "bg-emerald-500/20 text-emerald-300"}`, children: s.label === "scam" ? "Scam" : "Genuine" }), _jsx("span", { className: "flex-1", children: s.note }), _jsx("span", { className: "text-sm text-slate-400", children: LANGUAGE_NAMES[s.language] ?? s.language })] }) }, s.id));
                        }) }), scenarios.length > FEATURED.length && (_jsx("button", { className: "min-h-11 w-full text-sky-300", onClick: () => setShowAll(!showAll), children: showAll ? "Show fewer" : `Show all ${scenarios.length}` }))] }), _jsxs(Card, { className: "space-y-3", children: [_jsx("h2", { className: "text-sm font-semibold uppercase tracking-wide text-slate-400", children: "Your own recording" }), _jsxs("p", { className: "text-sm text-slate-300", children: ["Up to ", MAX_RECORDING_SECONDS / 60, " minutes. The file is decoded on this phone and never uploaded or stored: only its sound is streamed while it plays."] }), _jsx("input", { ref: fileInput, type: "file", accept: "audio/*", className: "hidden", onChange: (e) => void pick(e.target.files?.[0]) }), _jsx(Button, { className: "w-full", disabled: decoding, onClick: () => fileInput.current?.click(), children: _jsxs("span", { className: "inline-flex items-center gap-2", children: [_jsx(Icon, { name: "upload", className: "h-5 w-5" }), decoding ? "Reading…" : "Choose an audio file"] }) }), choice.kind === "file" && (_jsxs("p", { className: "rounded-2xl border border-sky-400 bg-sky-400/10 px-3 py-2", children: [choice.recording.name, " \u00B7 ", formatClock(choice.recording.seconds)] })), fileError && _jsx(Banner, { tone: "red", title: "Cannot use this file", children: fileError }), choice.kind === "file" && _jsx(LanguagePicker, { value: language, onChange: setLanguage })] }), _jsx(Button, { tone: "primary", className: "w-full", onClick: play, children: _jsxs("span", { className: "inline-flex items-center gap-2", children: [_jsx(Icon, { name: "play", className: "h-5 w-5" }), "Play ", choice.kind === "file" ? "my recording" : "test call"] }) }), choice.kind === "scenario" && (_jsxs("p", { className: "text-center text-xs text-slate-500", children: ["Warning language follows the call: ", LANGUAGES.map((l) => l.label).join(", "), "; Hinglish calls get Hindi."] }))] }));
}
function PlayingRecording({ controls, title, choice, summary }) {
    const { state, position } = controls;
    const elapsed = useElapsed(state.phase === "running" ? state.startedAt : null);
    const running = state.phase === "running";
    const total = choice.kind === "file" ? choice.recording.seconds : null;
    const lastLine = state.lines.at(-1);
    const progress = total ? position / total : lastLine ? lastLine.n / lastLine.of : 0;
    return (_jsxs("div", { className: "space-y-4", children: [_jsx("h1", { className: "text-3xl font-bold", children: "Recording review" }), state.error && _jsx(Banner, { tone: "red", title: "Problem", children: state.error }), _jsxs(Card, { className: "space-y-3", children: [_jsxs("p", { className: "flex items-center gap-2 font-semibold", children: [_jsx(Icon, { name: "wave", className: "h-5 w-5 text-sky-400" }), title] }), _jsx("div", { className: "h-2 overflow-hidden rounded-full bg-white/10", children: _jsx("div", { className: "h-full bg-gradient-to-r from-sky-400 to-fuchsia-500 transition-all", style: { width: `${Math.min(100, progress * 100)}%` } }) }), _jsx("p", { className: "text-center font-mono text-slate-300", children: total
                            ? `${formatClock(position)} / ${formatClock(total)}`
                            : `${lastLine ? `line ${lastLine.n} of ${lastLine.of}` : "starting"}${running ? ` · ${formatClock(elapsed)}` : ""}` }), state.phase !== "ended" && (_jsxs("div", { className: "flex justify-center gap-8", children: [_jsx(RoundButton, { icon: "check", label: "Not a scam", disabled: !running, onClick: () => controls.send("not_a_scam") }), _jsx(RoundButton, { icon: "stop", label: "Stop", tone: "danger", onClick: () => (running ? controls.send("hangup") : controls.reset()) })] }))] }), state.flags.length > 0 && (_jsxs("div", { children: [_jsx("h3", { className: "mb-2 text-sm font-semibold uppercase tracking-wide text-slate-400", children: "Flagged moments" }), _jsx("ul", { className: "space-y-2", children: state.flags.map((f) => (_jsxs("li", { className: "rounded-2xl border border-white/10 bg-white/5 px-4 py-3", children: [_jsxs("p", { className: "flex items-center justify-between", children: [_jsx("span", { className: "font-semibold", children: cueLabel(f.cue) }), _jsx("span", { className: "rounded-full bg-red-500/20 px-2 font-mono text-sm text-red-300", children: formatClock(f.seconds) })] }), f.line && _jsxs("p", { className: "mt-1 text-sm text-slate-300", children: [_jsx("span", { className: "text-slate-500", children: "Scripted line playing when flagged: " }), "\u201C", f.line, "\u201D"] })] }, f.cue))) })] })), _jsx(RiskMeter, { score: state.score, level: state.level }), state.phase !== "ended" && _jsx(AlertCard, { state: state }), _jsx(CueCards, { cues: state.cues }), state.phase === "ended" && _jsx(CallSummary, { state: state, ...summary })] }));
}
