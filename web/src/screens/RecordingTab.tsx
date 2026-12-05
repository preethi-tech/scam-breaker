import { useEffect, useRef, useState } from "react";
import { api, type ScenarioInfo } from "../lib/api";
import { cueLabel } from "../lib/events";
import { decodeRecording, MAX_RECORDING_SECONDS, type Recording } from "../lib/file";
import type { Backend, CallControls, LiveLanguage } from "../lib/useCall";
import { Banner } from "../components/Banner";
import { AlertCard, CallSummary, CueCards } from "../components/CallPanels";
import { RiskMeter } from "../components/RiskMeter";
import { Button, Card, Icon, LANGUAGES, LanguagePicker, RoundButton, formatClock } from "../components/ui";
import { useElapsed, type SummaryActions } from "./shared";

const FEATURED = ["scam_digital_arrest_cbi", "scam_customs_parcel", "genuine_bank_fraud_desk", "genuine_courier_otp"];
const LANGUAGE_NAMES: Record<string, string> = { en: "English", hi: "Hindi", ta: "Tamil", hinglish: "Hinglish" };

type Choice = { kind: "scenario"; id: string } | { kind: "file"; recording: Recording };

/** Play a synthetic test call, or the user's own recording, as the caller. */
export function RecordingTab({ controls, backend, pace, summary }:
  { controls: CallControls; backend: Backend; pace: number; summary: SummaryActions }) {
  const [scenarios, setScenarios] = useState<ScenarioInfo[]>([]);
  const [showAll, setShowAll] = useState(false);
  const [choice, setChoice] = useState<Choice>({ kind: "scenario", id: FEATURED[0] });
  const [language, setLanguage] = useState<LiveLanguage>("en");
  const [decoding, setDecoding] = useState(false);
  const [fileError, setFileError] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const { state } = controls;

  useEffect(() => {
    api.scenarios().then(setScenarios).catch(() => setLoadError("Cannot reach the backend."));
  }, []);

  if (state.mode === "recording" && state.phase !== "idle") {
    const title = choice.kind === "file" ? choice.recording.name : scenarios.find((s) => s.id === choice.id)?.note ?? choice.id;
    return <PlayingRecording controls={controls} title={title} choice={choice} summary={summary} />;
  }

  const listed = showAll ? scenarios : FEATURED.map((id) => scenarios.find((s) => s.id === id)).filter((s): s is ScenarioInfo => !!s);
  const pick = async (file: File | undefined) => {
    if (!file) return;
    setFileError(null);
    setDecoding(true);
    try {
      setChoice({ kind: "file", recording: await decodeRecording(file) });
    } catch (error) {
      setFileError(error instanceof Error ? error.message : "this file could not be read as audio");
    } finally {
      setDecoding(false);
    }
  };
  const play = () => {
    if (choice.kind === "file") controls.startRecording(choice.recording, language, backend);
    else controls.startScenario(choice.id, backend, pace);
  };

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-3xl font-bold">Recordings</h1>
        <p className="text-slate-400">Play a call as the caller. ScamBreaker listens exactly as it would on a real call.</p>
      </div>
      {loadError && <Banner tone="red" title={loadError} />}

      <Card className="space-y-2">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-400">Test calls (synthetic voices)</h2>
        <ul className="space-y-2">
          {listed.map((s) => {
            const selected = choice.kind === "scenario" && choice.id === s.id;
            return (
              <li key={s.id}>
                <button onClick={() => setChoice({ kind: "scenario", id: s.id })} aria-pressed={selected}
                  className={`flex w-full items-center gap-3 rounded-2xl border px-3 py-3 text-left ${selected ? "border-sky-400 bg-sky-400/10" : "border-white/10"}`}>
                  <span className={`rounded-full px-2 py-0.5 text-xs font-bold ${s.label === "scam" ? "bg-red-500/20 text-red-300" : "bg-emerald-500/20 text-emerald-300"}`}>
                    {s.label === "scam" ? "Scam" : "Genuine"}
                  </span>
                  <span className="flex-1">{s.note}</span>
                  <span className="text-sm text-slate-400">{LANGUAGE_NAMES[s.language] ?? s.language}</span>
                </button>
              </li>
            );
          })}
        </ul>
        {scenarios.length > FEATURED.length && (
          <button className="min-h-11 w-full text-sky-300" onClick={() => setShowAll(!showAll)}>
            {showAll ? "Show fewer" : `Show all ${scenarios.length}`}
          </button>
        )}
      </Card>

      <Card className="space-y-3">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-400">Your own recording</h2>
        <p className="text-sm text-slate-300">
          Up to {MAX_RECORDING_SECONDS / 60} minutes. The file is decoded on this phone and never uploaded or stored: only its
          sound is streamed while it plays.
        </p>
        <input ref={fileInput} type="file" accept="audio/*" className="hidden" onChange={(e) => void pick(e.target.files?.[0])} />
        <Button className="w-full" disabled={decoding} onClick={() => fileInput.current?.click()}>
          <span className="inline-flex items-center gap-2"><Icon name="upload" className="h-5 w-5" />{decoding ? "Reading…" : "Choose an audio file"}</span>
        </Button>
        {choice.kind === "file" && (
          <p className="rounded-2xl border border-sky-400 bg-sky-400/10 px-3 py-2">
            {choice.recording.name} · {formatClock(choice.recording.seconds)}
          </p>
        )}
        {fileError && <Banner tone="red" title="Cannot use this file">{fileError}</Banner>}
        {choice.kind === "file" && <LanguagePicker value={language} onChange={setLanguage} />}
      </Card>

      <Button tone="primary" className="w-full" onClick={play}>
        <span className="inline-flex items-center gap-2"><Icon name="play" className="h-5 w-5" />
          Play {choice.kind === "file" ? "my recording" : "test call"}</span>
      </Button>
      {choice.kind === "scenario" && (
        <p className="text-center text-xs text-slate-500">
          Warning language follows the call: {LANGUAGES.map((l) => l.label).join(", ")}; Hinglish calls get Hindi.
        </p>
      )}
    </div>
  );
}

function PlayingRecording({ controls, title, choice, summary }:
  { controls: CallControls; title: string; choice: Choice; summary: SummaryActions }) {
  const { state, position } = controls;
  const elapsed = useElapsed(state.phase === "running" ? state.startedAt : null);
  const running = state.phase === "running";
  const total = choice.kind === "file" ? choice.recording.seconds : null;
  const lastLine = state.lines.at(-1);
  const progress = total ? position / total : lastLine ? lastLine.n / lastLine.of : 0;

  return (
    <div className="space-y-4">
      <h1 className="text-3xl font-bold">Recording review</h1>
      {state.error && <Banner tone="red" title="Problem">{state.error}</Banner>}
      <Card className="space-y-3">
        <p className="flex items-center gap-2 font-semibold"><Icon name="wave" className="h-5 w-5 text-sky-400" />{title}</p>
        <div className="h-2 overflow-hidden rounded-full bg-white/10">
          <div className="h-full bg-gradient-to-r from-sky-400 to-fuchsia-500 transition-all" style={{ width: `${Math.min(100, progress * 100)}%` }} />
        </div>
        <p className="text-center font-mono text-slate-300">
          {total
            ? `${formatClock(position)} / ${formatClock(total)}`
            : `${lastLine ? `line ${lastLine.n} of ${lastLine.of}` : "starting"}${running ? ` · ${formatClock(elapsed)}` : ""}`}
        </p>
        {state.phase !== "ended" && (
          <div className="flex justify-center gap-8">
            <RoundButton icon="check" label="Not a scam" disabled={!running} onClick={() => controls.send("not_a_scam")} />
            <RoundButton icon="stop" label="Stop" tone="danger" onClick={() => (running ? controls.send("hangup") : controls.reset())} />
          </div>
        )}
      </Card>

      {state.flags.length > 0 && (
        <div>
          <h3 className="mb-2 text-sm font-semibold uppercase tracking-wide text-slate-400">Flagged moments</h3>
          <ul className="space-y-2">
            {state.flags.map((f) => (
              <li key={f.cue} className="rounded-2xl border border-white/10 bg-white/5 px-4 py-3">
                <p className="flex items-center justify-between">
                  <span className="font-semibold">{cueLabel(f.cue)}</span>
                  <span className="rounded-full bg-red-500/20 px-2 font-mono text-sm text-red-300">{formatClock(f.seconds)}</span>
                </p>
                {f.line && <p className="mt-1 text-sm text-slate-300"><span className="text-slate-500">Scripted line playing when flagged: </span>“{f.line}”</p>}
              </li>
            ))}
          </ul>
        </div>
      )}

      <RiskMeter score={state.score} level={state.level} />
      {state.phase !== "ended" && <AlertCard state={state} />}
      <CueCards cues={state.cues} />
      {state.phase === "ended" && <CallSummary state={state} {...summary} />}
    </div>
  );
}
