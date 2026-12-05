import { useState } from "react";
import type { Backend, CallControls, LiveLanguage } from "../lib/useCall";
import { Banner } from "../components/Banner";
import { AlertCard, CallSummary, CueCards } from "../components/CallPanels";
import { RiskMeter } from "../components/RiskMeter";
import { Button, Card, Icon, LanguagePicker, LevelBars, formatClock } from "../components/ui";
import { useElapsed, type SummaryActions } from "./shared";

const TRY_SAYING = [
  "“I am calling from the CBI. There is an arrest warrant in your name. Do not tell your family.”",
  "“You are guaranteed thirty percent a month. Only ten minutes left: install our app and send fifty thousand.”",
  "“Your account closes in half an hour. Tell me the OTP you just received.”",
];

/** One phone, no call: speak like a scam caller and ScamBreaker listens through this phone's mic. */
export function MicTab({ controls, backend, summary }: { controls: CallControls; backend: Backend; summary: SummaryActions }) {
  const [language, setLanguage] = useState<LiveLanguage>("en");
  const { state, level, muted } = controls;
  const active = state.mode === "mic" && state.phase !== "idle";
  const listening = active && state.phase === "running";
  const elapsed = useElapsed(listening ? state.startedAt : null);

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-3xl font-bold">Live microphone</h1>
        <p className="text-slate-400">No call needed. Speak like a scam caller; ScamBreaker listens through this phone.</p>
      </div>
      {state.error && active && <Banner tone="red" title="Problem">{state.error}</Banner>}

      <div className="flex flex-col items-center gap-3 py-2">
        <button aria-label={listening ? "Stop listening" : "Start listening"} disabled={active && !listening && state.phase !== "ended"}
          onClick={() => (listening ? controls.send("hangup") : controls.startMic(language, backend))}
          className={`grid h-40 w-40 place-items-center rounded-full bg-gradient-to-br from-blue-600 to-fuchsia-600 shadow-[0_0_60px_rgba(139,92,246,0.45)] transition active:scale-95 ${listening ? "ring-8 ring-violet-500/30" : ""}`}
          style={listening ? { boxShadow: `0 0 ${40 + level * 120}px rgba(139,92,246,${0.4 + level * 0.5})` } : undefined}>
          <Icon name={listening ? "mic" : "mic"} className="h-16 w-16 text-white" />
        </button>
        {listening ? (
          <div className="flex items-center gap-2 text-sky-300">
            <LevelBars level={muted ? 0 : level} bars={5} />
            <span className="text-lg">Listening · {formatClock(elapsed)}</span>
          </div>
        ) : active && state.phase === "connecting" ? (
          <p className="text-slate-300">Starting…</p>
        ) : (
          <p className="text-slate-300">Tap to start listening</p>
        )}
      </div>

      {!active && (
        <Card className="space-y-3">
          <LanguagePicker value={language} onChange={setLanguage} />
          <div>
            <p className="text-sm font-semibold uppercase tracking-wide text-slate-400">Try saying</p>
            <ul className="mt-1 space-y-1 text-slate-300">{TRY_SAYING.map((line) => <li key={line}>{line}</li>)}</ul>
            <p className="mt-2 text-xs text-slate-500">Speak in English, Hindi or Tamil, or mix them. Nothing you say is stored.</p>
          </div>
        </Card>
      )}

      {active && state.phase !== "connecting" && (
        <>
          <RiskMeter score={state.score} level={state.level} />
          {state.phase !== "ended" && <AlertCard state={state} />}
          <CueCards cues={state.cues} />
        </>
      )}
      {listening && (
        <div className="grid grid-cols-2 gap-2">
          <Button onClick={() => controls.send("not_a_scam")}>Not a scam</Button>
          <Button tone="light" onClick={() => controls.send("hangup")}>
            <span className="inline-flex items-center gap-2"><Icon name="stop" className="h-4 w-4" />Stop listening</span>
          </Button>
        </div>
      )}
      {active && state.phase === "ended" && <CallSummary state={state} {...summary} />}
    </div>
  );
}
