import { Fragment as _Fragment, jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useCallback, useEffect, useRef, useState } from "react";
import { FramePlayer } from "../lib/audio";
import { MicStreamer } from "../lib/mic";
import { WS_UNAUTHORIZED, wsUrl } from "../lib/useCall";
import { Banner } from "../components/Banner";
import { AlertCard, CallSummary, CueCards } from "../components/CallPanels";
import { RiskMeter } from "../components/RiskMeter";
import { Button, Card, Icon, LanguagePicker, LevelBars, RoundButton, formatClock } from "../components/ui";
import { useElapsed } from "./shared";
/** Two phones: the protected person, and a teammate who plays the scam caller. */
export function CallTab({ controls, backend, initialCode, summary }) {
    const [role, setRole] = useState(initialCode ? "join" : "choose");
    const [language, setLanguage] = useState("en");
    const { state } = controls;
    const mine = state.mode === "call" && state.phase !== "idle";
    if (mine)
        return _jsx(ProtectedCall, { controls: controls, summary: summary });
    if (role === "join")
        return _jsx(JoinAsCaller, { initialCode: initialCode, onBack: () => setRole("choose") });
    return (_jsxs("div", { className: "space-y-4", children: [_jsxs("div", { children: [_jsx("h1", { className: "text-3xl font-bold", children: "Live call" }), _jsx("p", { className: "text-slate-400", children: "Two phones, real voices. Use earphones on both." })] }), _jsxs(Card, { className: "space-y-3", children: [_jsxs("p", { className: "flex items-center gap-2 text-lg font-semibold", children: [_jsx(Icon, { name: "shield", className: "h-6 w-6 text-sky-400" }), " Protect my call"] }), _jsx("p", { className: "text-slate-300", children: "You get a code. ScamBreaker listens to the caller only, and warns you alone." }), _jsx(LanguagePicker, { value: language, onChange: setLanguage }), _jsx(Button, { tone: "primary", className: "w-full", onClick: () => controls.startLive(language, backend), children: "Start protected call" })] }), _jsxs(Card, { className: "space-y-3", children: [_jsxs("p", { className: "flex items-center gap-2 text-lg font-semibold", children: [_jsx(Icon, { name: "user", className: "h-6 w-6 text-fuchsia-400" }), " Join as caller"] }), _jsx("p", { className: "text-slate-300", children: "For the demo: a teammate plays the scammer on a second phone." }), _jsx(Button, { className: "w-full", onClick: () => setRole("join"), children: "Enter a code" })] })] }));
}
function ProtectedCall({ controls, summary }) {
    const { state, muted, level } = controls;
    const elapsed = useElapsed(state.phase === "running" ? state.startedAt : null);
    const waiting = state.phase === "connecting";
    const live = state.phase === "running";
    return (_jsxs("div", { className: "space-y-4", children: [_jsxs("div", { children: [_jsx("h1", { className: "text-3xl font-bold", children: "Live call" }), _jsx("p", { className: "text-slate-400", children: waiting ? "Waiting for the caller…" : live ? `Connected · ${formatClock(elapsed)}` : "Call ended" })] }), state.error && _jsx(Banner, { tone: "red", title: "Problem", children: state.error }), waiting && state.roomCode && (_jsxs(Card, { className: "text-center", children: [_jsx("p", { className: "text-slate-300", children: "Ask the caller to join with this code" }), _jsx("p", { className: "mt-1 font-mono text-5xl font-bold tracking-[0.2em]", children: state.roomCode })] })), !waiting && (_jsxs("div", { className: "flex items-center justify-around", children: [_jsx(Avatar, { label: "You" }), _jsx(LevelBars, { level: muted ? 0 : level }), _jsx(Avatar, { label: "Caller" })] })), state.notice && live && _jsx("p", { className: "text-center text-sm text-emerald-300", children: state.notice }), !waiting && (_jsxs(_Fragment, { children: [_jsx(RiskMeter, { score: state.score, level: state.level }), state.phase !== "ended" && _jsx(AlertCard, { state: state }), _jsx(CueCards, { cues: state.cues })] })), state.phase === "ended" ? (_jsx(CallSummary, { state: state, ...summary })) : (_jsxs("div", { className: "flex justify-around pt-2", children: [_jsx(RoundButton, { icon: muted ? "micOff" : "mic", label: muted ? "Unmute" : "Mute", active: muted, disabled: !live, onClick: () => controls.setMuted(!muted) }), _jsx(RoundButton, { icon: "check", label: "Not a scam", disabled: !live, onClick: () => controls.send("not_a_scam") }), _jsx(RoundButton, { icon: "phoneOff", label: "End call", tone: "danger", onClick: () => (live ? controls.send("hangup") : controls.reset()) })] }))] }));
}
function Avatar({ label }) {
    return (_jsxs("div", { className: "flex flex-col items-center gap-1", children: [_jsx("div", { className: "grid h-16 w-16 place-items-center rounded-full bg-gradient-to-b from-slate-700 to-slate-800", children: _jsx(Icon, { name: "user", className: "h-8 w-8 text-sky-400" }) }), _jsx("span", { className: "font-semibold", children: label })] }));
}
/** The caller's phone in a live demo call. It is told only hold, resume and end: never risk, signs or alerts. */
function JoinAsCaller({ initialCode, onBack }) {
    const [code, setCode] = useState(initialCode);
    const [status, setStatus] = useState("idle");
    const [error, setError] = useState(null);
    const [muted, setMuted] = useState(false);
    const [connectedAt, setConnectedAt] = useState(null);
    const socket = useRef(null);
    const mic = useRef(null);
    const player = useRef(null);
    const mutedRef = useRef(false);
    const elapsed = useElapsed(status === "connected" || status === "hold" ? connectedAt : null);
    const stop = useCallback(() => {
        socket.current?.close();
        mic.current?.stop();
        player.current?.close();
        socket.current = mic.current = player.current = null;
    }, []);
    useEffect(() => stop, [stop]);
    const join = () => {
        stop();
        setError(null);
        setStatus("joining");
        player.current = new FramePlayer(); // created inside the click so the browser allows audio
        const streamer = new MicStreamer();
        mic.current = streamer;
        const ws = new WebSocket(wsUrl(`/ws/live-caller/${code}`));
        ws.binaryType = "arraybuffer";
        socket.current = ws;
        const micReady = streamer.start((pcm) => {
            if (!mutedRef.current && ws.readyState === WebSocket.OPEN)
                ws.send(pcm);
        });
        // The notice must not play while this phone is still asking for the microphone: the server waits for "ready".
        const announceReady = async () => {
            await micReady;
            await player.current?.resume();
            const tell = () => ws.send(JSON.stringify({ type: "ready" }));
            if (ws.readyState === WebSocket.OPEN)
                tell();
            else
                ws.addEventListener("open", tell, { once: true });
        };
        announceReady().catch((e) => {
            setError(`microphone unavailable: ${e instanceof Error ? e.message : String(e)}`);
            stop();
            setStatus("idle");
        });
        ws.onmessage = (message) => {
            if (typeof message.data !== "string") {
                player.current?.play(message.data);
                return;
            }
            const event = JSON.parse(message.data);
            if (event.type === "error")
                setError(event.message);
            else if (event.type === "connected") {
                setConnectedAt(Date.now());
                setStatus("connected");
            }
            else
                setStatus(event.type === "resumed" ? "connected" : event.type);
        };
        ws.onerror = () => setError("cannot reach the backend; is it running?");
        ws.onclose = (event) => {
            if (event.code === WS_UNAUTHORIZED)
                setError("the backend rejected the sign-in");
            mic.current?.stop();
            setStatus((s) => (s === "joining" ? "idle" : "ended"));
        };
    };
    const toggleMute = () => {
        mutedRef.current = !mutedRef.current;
        setMuted(mutedRef.current);
    };
    const inCall = status === "connected" || status === "hold";
    return (_jsxs("div", { className: "space-y-4", children: [_jsxs("div", { children: [_jsx("h1", { className: "text-3xl font-bold", children: "Caller (demo)" }), _jsx("p", { className: "text-slate-400", children: inCall ? `Connected · ${formatClock(elapsed)}` : "Enter the code shown on the protected phone." })] }), !inCall && (_jsxs(Card, { className: "space-y-3", children: [_jsx("input", { className: "w-full rounded-2xl border border-white/15 bg-slate-900 p-3 text-center font-mono text-4xl tracking-[0.3em]", inputMode: "numeric", maxLength: 6, "aria-label": "Room code", value: code, disabled: status === "joining", onChange: (e) => setCode(e.target.value.replace(/\D/g, "")) }), _jsx(Button, { tone: "primary", className: "w-full", disabled: code.length !== 6 || status === "joining", onClick: join, children: status === "joining" ? "Connecting…" : "Join call" }), _jsx(Button, { className: "w-full", onClick: onBack, children: "Back" })] })), error && _jsx(Banner, { tone: "red", title: "Problem", children: error }), status === "connected" && _jsx(Banner, { tone: "green", title: "Connected. Speak now.", children: "You never hear ScamBreaker." }), status === "hold" && (_jsx(Banner, { tone: "slate", title: "On hold", children: "You hear silence: ScamBreaker is talking to the protected person. A real caller would only hear the silence; this message is here for the demo." })), status === "ended" && _jsx(Banner, { tone: "slate", title: "Call ended." }), inCall && (_jsxs("div", { className: "flex justify-around pt-2", children: [_jsx(RoundButton, { icon: muted ? "micOff" : "mic", label: muted ? "Unmute" : "Mute", active: muted, onClick: toggleMute }), _jsx(RoundButton, { icon: "phoneOff", label: "End call", tone: "danger", onClick: () => socket.current?.send(JSON.stringify({ type: "hangup" })) })] }))] }));
}
