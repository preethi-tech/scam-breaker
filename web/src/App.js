import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { FirebaseError } from "firebase/app";
import { useEffect, useState } from "react";
import { useCall } from "./lib/useCall";
import { Button, Icon, Segmented, Sheet } from "./components/ui";
import { CallTab } from "./screens/CallTab";
import { FamilyAlert } from "./screens/FamilyAlert";
import { MicTab } from "./screens/MicTab";
import { Privacy } from "./screens/Privacy";
import { RecordingTab } from "./screens/RecordingTab";
import { Report } from "./screens/Report";
import { hasFirebaseConfig, initializeFirebase } from "./firebase";
const JOIN_CODE = new URLSearchParams(window.location.search).get("join")?.replace(/\D/g, "").slice(0, 6) ?? "";
const DEV_KEY = "scambreaker.developer";
export default function App() {
    const [tab, setTab] = useState("call");
    const [sheet, setSheet] = useState(null);
    const [signIn, setSignIn] = useState("pending");
    const [signInError, setSignInError] = useState("");
    const [developer, setDeveloper] = useState(() => localStorage.getItem(DEV_KEY) === "1");
    const [backend, setBackend] = useState("gemini");
    const [pace, setPace] = useState(1.5);
    const controls = useCall();
    const { state } = controls;
    const busy = state.phase === "connecting" || state.phase === "running";
    useEffect(() => {
        initializeFirebase().then(() => setSignIn(hasFirebaseConfig ? "signed-in" : "signed-out"), (error) => {
            console.error("Firebase sign-in failed", error);
            setSignInError(error instanceof FirebaseError ? error.code : String(error));
            setSignIn("failed");
        });
    }, []);
    const toggleDeveloper = () => {
        localStorage.setItem(DEV_KEY, developer ? "0" : "1");
        if (developer)
            setBackend("gemini");
        setDeveloper(!developer);
    };
    const summary = { onFamily: () => setSheet("family"), onReport: () => setSheet("report"), onAgain: controls.reset };
    if (signIn === "pending" || signIn === "failed") {
        return (_jsx(Shell, { onMenu: null, children: _jsx("p", { className: "text-slate-300", role: "status", children: signIn === "pending"
                    ? "Signing in…"
                    : `Sign-in failed (${signInError}). In the Firebase console, open Authentication, click Get started, then enable Anonymous under Sign-in method. Reload after that.` }) }));
    }
    const switchTab = (next) => {
        if (busy && state.mode !== next)
            return; // one test at a time
        setTab(next);
    };
    const tabs = ["call", "recording", "mic"].map((value) => ({
        value,
        label: { call: "Call", recording: "Recording", mic: "Mic" }[value],
        dot: busy && state.mode === value,
    }));
    return (_jsxs(Shell, { onMenu: () => setSheet("menu"), children: [_jsx(Segmented, { label: "Ways to test", options: tabs, value: tab, onChange: switchTab }), busy && state.mode !== tab && (_jsx("p", { className: "text-center text-sm text-amber-300", children: "A test is running in another tab. End it to start a new one." })), _jsxs("main", { className: "pt-2", children: [tab === "call" && _jsx(CallTab, { controls: controls, backend: backend, initialCode: JOIN_CODE, summary: summary }), tab === "recording" && _jsx(RecordingTab, { controls: controls, backend: backend, pace: pace, summary: summary }), tab === "mic" && _jsx(MicTab, { controls: controls, backend: backend, summary: summary })] }), sheet === "menu" && (_jsx(Sheet, { title: "Menu", onClose: () => setSheet(null), children: _jsxs("div", { className: "grid gap-2", children: [_jsx(Button, { onClick: () => setSheet("privacy"), children: "Privacy & data" }), _jsx(Button, { onClick: () => setSheet("family"), disabled: !state.alert, children: "Family alert (last call)" }), _jsx(Button, { onClick: () => setSheet("report"), disabled: state.phase !== "ended", children: "1930 report (last call)" }), _jsxs(Button, { onClick: toggleDeveloper, children: ["Developer mode: ", developer ? "on" : "off"] }), developer && _jsx(Button, { onClick: () => setSheet("developer"), children: "Developer settings & log" }), _jsxs("p", { className: "pt-2 text-center text-sm text-slate-400", children: [signIn === "signed-in" ? "Signed in anonymously." : "Not signed in (no Firebase config).", " Prototype: no phone network is involved."] })] }) })), sheet === "privacy" && _jsx(Sheet, { title: "Privacy & data", onClose: () => setSheet(null), children: _jsx(Privacy, { refreshKey: state.phase, onDeleted: controls.reset }) }), sheet === "family" && _jsx(Sheet, { title: "Family alert", onClose: () => setSheet(null), children: _jsx(FamilyAlert, { state: state }) }), sheet === "report" && _jsx(Sheet, { title: "1930 report draft", onClose: () => setSheet(null), children: _jsx(Report, { state: state }) }), sheet === "developer" && (_jsx(Sheet, { title: "Developer", onClose: () => setSheet(null), children: _jsxs("div", { className: "space-y-3", children: [_jsxs("label", { className: "flex items-center justify-between gap-3", children: ["Guardian", _jsxs("select", { className: "min-h-11 rounded-xl border border-white/15 bg-slate-900 px-3", value: backend, disabled: busy, onChange: (e) => setBackend(e.target.value), children: [_jsx("option", { value: "gemini", children: "Gemini Live (uses credits)" }), _jsx("option", { value: "scripted", children: "Scripted (offline, recordings only)" })] })] }), _jsxs("label", { className: "flex items-center justify-between gap-3", children: ["Seconds between test-call lines", _jsx("input", { className: "min-h-11 w-24 rounded-xl border border-white/15 bg-slate-900 px-3", type: "number", min: 0, step: 0.5, value: pace, disabled: busy, onChange: (e) => setPace(Number(e.target.value)) })] }), _jsx("p", { className: "text-xs text-slate-500", children: "The scripted guardian replays labelled cues and ignores audio, so it only works for test calls." }), _jsxs("h3", { className: "pt-2 font-semibold", children: ["Event log (", state.log.length, ")"] }), _jsx("pre", { className: "max-h-80 overflow-auto rounded-2xl bg-black/40 p-3 text-xs", children: state.log.join("\n") || "No events yet." })] }) }))] }));
}
function Shell({ onMenu, children }) {
    return (_jsx("div", { className: "min-h-screen bg-[radial-gradient(ellipse_at_top,_#1e1b4b_0%,_#0b1020_55%,_#05070f_100%)] text-white", children: _jsxs("div", { className: "mx-auto max-w-md space-y-4 px-4 pb-10 pt-5", children: [_jsxs("header", { className: "flex items-center gap-3", children: [_jsx("div", { className: "grid h-12 w-12 place-items-center rounded-2xl bg-gradient-to-b from-blue-500 to-blue-700", children: _jsx(Icon, { name: "shield", className: "h-7 w-7 text-white" }) }), _jsxs("div", { className: "flex-1", children: [_jsx("p", { className: "text-2xl font-bold leading-tight", children: "Scam Breaker" }), _jsx("p", { className: "text-sm text-slate-400", children: "Real-time call protection" })] }), onMenu && (_jsx("button", { onClick: onMenu, "aria-label": "Menu", className: "grid h-12 w-12 place-items-center rounded-full bg-white/10", children: _jsx(Icon, { name: "menu" }) }))] }), children] }) }));
}
