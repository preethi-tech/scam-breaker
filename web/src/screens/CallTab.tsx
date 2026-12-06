import { useCallback, useEffect, useRef, useState } from "react";
import { FramePlayer } from "../lib/audio";
import type { CallerEvent } from "../lib/events";
import { MicStreamer } from "../lib/mic";
import { WS_UNAUTHORIZED, wsUrl, type Backend, type CallControls, type LiveLanguage } from "../lib/useCall";
import { Banner } from "../components/Banner";
import { AlertCard, CallSummary, CueCards } from "../components/CallPanels";
import { RiskMeter } from "../components/RiskMeter";
import { Button, Card, Icon, LanguagePicker, LevelBars, RoundButton, formatClock } from "../components/ui";
import { SCREEN_TEXT } from "../lib/protection";
import { useElapsed, type SummaryActions } from "./shared";

type Role = "choose" | "protect" | "join";

/** Two phones: the protected person, and a teammate who plays the scam caller. */
export function CallTab({ controls, backend, initialCode, summary }:
  { controls: CallControls; backend: Backend; initialCode: string; summary: SummaryActions }) {
  const [role, setRole] = useState<Role>(initialCode ? "join" : "choose");
  const [language, setLanguage] = useState<LiveLanguage>("en");
  const { state } = controls;
  const mine = state.mode === "call" && state.phase !== "idle";

  if (mine) return <ProtectedCall controls={controls} summary={summary} />;
  if (role === "join") return <JoinAsCaller initialCode={initialCode} onBack={() => setRole("choose")} />;
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-3xl font-bold">Live call</h1>
        <p className="text-slate-400">Two phones, real voices. Use earphones on both. The phone that starts the call is the one being called: it is the only phone that shows alerts.</p>
      </div>
      <Card className="space-y-3">
        <p className="flex items-center gap-2 text-lg font-semibold"><Icon name="shield" className="h-6 w-6 text-sky-400" /> I'm being called</p>
        <p className="text-slate-300">You are the person ScamBreaker protects. You get a code to give the caller. It listens to the whole call, keeps none of it, and warns only you.</p>
        <LanguagePicker value={language} onChange={setLanguage} />
        <Button tone="primary" className="w-full" onClick={() => controls.startLive(language, backend)}>Start protected call</Button>
      </Card>
      <Card className="space-y-3">
        <p className="flex items-center gap-2 text-lg font-semibold"><Icon name="user" className="h-6 w-6 text-fuchsia-400" /> I'm the caller (demo)</p>
        <p className="text-slate-300">For the demo: you play the scammer on a second phone, using the code from the protected phone. You never see alerts here: they appear on the protected phone.</p>
        <Button className="w-full" onClick={() => setRole("join")}>Enter a code</Button>
      </Card>
    </div>
  );
}

function ProtectedCall({ controls, summary }: { controls: CallControls; summary: SummaryActions }) {
  const { state, muted, level } = controls;
  const elapsed = useElapsed(state.phase === "running" ? state.startedAt : null);
  const waiting = state.phase === "connecting";
  const live = state.phase === "running";
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-3xl font-bold">Live call</h1>
        <p className="text-slate-400">
          {waiting ? "Waiting for the caller…" : live ? `Connected · ${formatClock(elapsed)}` : "Call ended"}
        </p>
      </div>
      {state.error && <Banner tone="red" title="Problem">{state.error}</Banner>}
      {waiting && state.roomCode && (
        <Card className="text-center">
          <p className="text-slate-300">Ask the caller to join with this code</p>
          <p className="mt-1 font-mono text-5xl font-bold tracking-[0.2em]">{state.roomCode}</p>
          <p className="mt-2 text-sm text-slate-400">You are the person being called. Alerts appear on this phone, not the caller's.</p>
        </Card>
      )}
      {!waiting && (
        <div className="flex items-center justify-around">
          <Avatar label="You" />
          <LevelBars level={muted ? 0 : level} />
          <Avatar label={state.caller?.name ?? state.caller?.number ?? "Caller"} />
        </div>
      )}
      {state.caller && live && <p className="text-center text-sm text-slate-300">{SCREEN_TEXT[state.caller.reason]}</p>}
      {!waiting && (
        <>
          <RiskMeter score={state.score} level={state.level} />
          {state.phase !== "ended" && <AlertCard state={state} onProtect={controls.protect} />}
          <CueCards cues={state.cues} />
        </>
      )}
      {state.phase === "ended" ? (
        <CallSummary state={state} {...summary} />
      ) : (
        <div className="flex justify-around pt-2">
          <RoundButton icon={muted ? "micOff" : "mic"} label={muted ? "Unmute" : "Mute"} active={muted} disabled={!live}
            onClick={() => controls.setMuted(!muted)} />
          <RoundButton icon="check" label="Not a scam" disabled={!live} onClick={() => controls.send("not_a_scam")} />
          <RoundButton icon="phoneOff" label="End call" tone="danger"
            onClick={() => (live ? controls.send("hangup") : controls.reset())} />
        </div>
      )}
    </div>
  );
}

function Avatar({ label }: { label: string }) {
  return (
    <div className="flex flex-col items-center gap-1">
      <div className="grid h-16 w-16 place-items-center rounded-full bg-gradient-to-b from-slate-700 to-slate-800">
        <Icon name="user" className="h-8 w-8 text-sky-400" />
      </div>
      <span className="font-semibold">{label}</span>
    </div>
  );
}

type CallerStatus = "idle" | "joining" | "connected" | "hold" | "ended";

/** The caller's phone in a live demo call. It is told only hold, resume and end: never risk, signs or alerts. */
function JoinAsCaller({ initialCode, onBack }: { initialCode: string; onBack: () => void }) {
  const [code, setCode] = useState(initialCode);
  const [number, setNumber] = useState("");
  const [status, setStatus] = useState<CallerStatus>("idle");
  const [error, setError] = useState<string | null>(null);
  const [muted, setMuted] = useState(false);
  const [connectedAt, setConnectedAt] = useState<number | null>(null);
  const socket = useRef<WebSocket | null>(null);
  const mic = useRef<MicStreamer | null>(null);
  const player = useRef<FramePlayer | null>(null);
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
    // First message: the demo's caller ID. A real phone network would supply it; empty means no caller ID.
    ws.addEventListener("open", () => ws.send(JSON.stringify({ type: "caller_id", number })), { once: true });
    const micReady = streamer.start((pcm) => {
      if (!mutedRef.current && ws.readyState === WebSocket.OPEN) ws.send(pcm);
    });
    micReady.then(() => player.current?.resume()).catch((e: unknown) => {
      setError(`microphone unavailable: ${e instanceof Error ? e.message : String(e)}`);
      stop();
      setStatus("idle");
    });
    ws.onmessage = (message) => {
      if (typeof message.data !== "string") {
        player.current?.play(message.data as ArrayBuffer);
        return;
      }
      const event = JSON.parse(message.data) as CallerEvent;
      if (event.type === "error") setError(event.message);
      else if (event.type === "connected") {
        setConnectedAt(Date.now());
        setStatus("connected");
      } else setStatus(event.type === "resumed" ? "connected" : event.type);
    };
    ws.onerror = () => setError("cannot reach the backend; is it running?");
    ws.onclose = (event) => {
      if (event.code === WS_UNAUTHORIZED) setError("the backend rejected the sign-in");
      mic.current?.stop();
      setStatus((s) => (s === "joining" ? "idle" : "ended"));
    };
  };

  const toggleMute = () => {
    mutedRef.current = !mutedRef.current;
    setMuted(mutedRef.current);
  };
  const inCall = status === "connected" || status === "hold";

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-3xl font-bold">Caller (demo)</h1>
        <p className="text-slate-400">
          {inCall ? `Connected · ${formatClock(elapsed)}` : "Enter the code shown on the protected phone."}
        </p>
      </div>
      {!inCall && (
        <Card className="space-y-3">
          <input className="w-full rounded-2xl border border-white/15 bg-slate-900 p-3 text-center font-mono text-4xl tracking-[0.3em]"
            inputMode="numeric" maxLength={6} aria-label="Room code" value={code}
            disabled={status === "joining"} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} />
          <label className="block text-slate-300">
            Your number, shown as caller ID (optional)
            <input className="mt-1 block min-h-11 w-full rounded-xl border border-white/15 bg-slate-900 p-2 text-white"
              inputMode="tel" autoComplete="off" placeholder="+91 98765 43210" value={number}
              disabled={status === "joining"} onChange={(e) => setNumber(e.target.value.slice(0, 20))} />
          </label>
          <Button tone="primary" className="w-full" disabled={code.length !== 6 || status === "joining"} onClick={join}>
            {status === "joining" ? "Connecting…" : "Join call"}
          </Button>
          <Button className="w-full" onClick={onBack}>Back</Button>
        </Card>
      )}
      {error && <Banner tone="red" title="Problem">{error}</Banner>}
      {status === "connected" && <Banner tone="green" title="Connected. Speak now.">You are the caller. You never hear ScamBreaker, and alerts appear only on the protected phone.</Banner>}
      {status === "hold" && (
        <Banner tone="slate" title="On hold">
          You hear silence: ScamBreaker is talking to the protected person. A real caller would only hear the silence;
          this message is here for the demo.
        </Banner>
      )}
      {status === "ended" && <Banner tone="slate" title="Call ended." />}
      {inCall && (
        <div className="flex justify-around pt-2">
          <RoundButton icon={muted ? "micOff" : "mic"} label={muted ? "Unmute" : "Mute"} active={muted} onClick={toggleMute} />
          <RoundButton icon="phoneOff" label="End call" tone="danger" onClick={() => socket.current?.send(JSON.stringify({ type: "hangup" }))} />
        </div>
      )}
    </div>
  );
}
