import { useEffect, useState } from "react";
import { api, type ScenarioInfo } from "../lib/api";
import type { CallState } from "../lib/callState";
import type { Latency } from "../lib/events";
import type { Backend, LiveLanguage } from "../lib/useCall";
import { BigButton, Banner } from "../components/Banner";
import { CueBadges } from "../components/CueBadges";
import { RiskMeter } from "../components/RiskMeter";

interface Props {
  state: CallState;
  start: (scenarioId: string, backend: Backend, pace: number) => void;
  startLive: (language: LiveLanguage) => void;
  send: (type: "stop" | "not_a_scam" | "hangup") => void;
  reset: () => void;
}

const LANGUAGES: [LiveLanguage, string][] = [
  ["en", "English"],
  ["hi", "Hindi"],
  ["ta", "Tamil"],
];

const TIMING_LABELS: [keyof Latency, string][] = [
  ["first_cue_ms", "Caller starts speaking → first scam sign reported"],
  ["speak_ms", "Caller starts speaking → decision to warn aloud"],
  ["whisper_ms", "Decision → whisper reaches you"],
  ["voice_ms", "Decision → Gemini's own voice"],
];

const INPUT_LABELS = {
  audio: "synthetic audio fixtures",
  text: "text (no audio fixtures; run scripts/synthesize_scenarios.py)",
  mic: "live microphones on two devices",
};

const FEATURED: [string, string][] = [
  ["Digital arrest scam", "scam_digital_arrest_cbi"],
  ["Customs parcel", "scam_customs_parcel"],
  ["Genuine bank call", "genuine_bank_fraud_desk"],
  ["Courier OTP", "genuine_courier_otp"],
];

export function LiveCall({ state, start, startLive, send, reset }: Props) {
  const [scenarios, setScenarios] = useState<ScenarioInfo[]>([]);
  const [scenarioId, setScenarioId] = useState(FEATURED[0][1]);
  const [backend, setBackend] = useState<Backend>("scripted");
  const [pace, setPace] = useState(1.5);
  const [language, setLanguage] = useState<LiveLanguage>("en");
  const [loadError, setLoadError] = useState<string | null>(null);
  const live = state.phase === "connecting" || state.phase === "running";
  const waitingForCaller = state.phase === "connecting" && state.roomCode !== null;

  useEffect(() => {
    api.scenarios().then(setScenarios).catch(() => setLoadError("Cannot reach the backend at the configured address."));
  }, []);

  return (
    <div className="space-y-4">
      {loadError && <Banner tone="red" title={loadError}>Start it with: python -m uvicorn server.main:app --port 8080</Banner>}

      <section className="space-y-3 rounded-xl border-2 border-blue-700 bg-white p-4" aria-label="Start a live protected call">
        <h2 className="text-xl font-bold">Live call (two devices)</h2>
        <p className="text-slate-700">
          You are the protected person. A second device opens the <strong>Caller</strong> tab and joins with your code.
          Real voices, real Gemini Live. Use earphones on both devices so the speakers do not echo.
        </p>
        <div className="flex flex-wrap items-center gap-3 text-lg">
          <label>
            Your language{" "}
            <select className="rounded-lg border-2 border-slate-400 p-1" value={language} disabled={live} onChange={(e) => setLanguage(e.target.value as LiveLanguage)}>
              {LANGUAGES.map(([code, name]) => (
                <option key={code} value={code}>{name}</option>
              ))}
            </select>
          </label>
          <BigButton tone="primary" disabled={live} onClick={() => startLive(language)}>
            Start protected call
          </BigButton>
        </div>
        {waitingForCaller && (
          <div className="rounded-xl bg-blue-50 p-4 text-center" role="status">
            <p className="text-lg">Ask the caller to join with this code</p>
            <p className="font-mono text-5xl font-bold tracking-widest text-blue-900">{state.roomCode}</p>
          </div>
        )}
      </section>

      <section className="space-y-3 rounded-xl border-2 border-slate-300 bg-white p-4" aria-label="Start a mock call">
        <h2 className="text-xl font-bold">Mock call</h2>
        <div className="flex flex-wrap gap-2">
          {FEATURED.map(([label, id]) => (
            <BigButton key={id} tone={scenarioId === id ? "primary" : "plain"} onClick={() => setScenarioId(id)} disabled={live}>
              {label}
            </BigButton>
          ))}
        </div>
        <label className="block text-lg">
          All {scenarios.length} scenarios
          <select
            className="mt-1 block w-full rounded-lg border-2 border-slate-400 p-2"
            value={scenarioId}
            disabled={live}
            onChange={(e) => setScenarioId(e.target.value)}
          >
            {scenarios.map((s) => (
              <option key={s.id} value={s.id}>
                [{s.label}] {s.id} ({s.language})
              </option>
            ))}
          </select>
        </label>
        <div className="flex flex-wrap items-center gap-4 text-lg">
          <label>
            Guardian{" "}
            <select className="rounded-lg border-2 border-slate-400 p-1" value={backend} disabled={live} onChange={(e) => setBackend(e.target.value as Backend)}>
              <option value="scripted">scripted (offline)</option>
              <option value="gemini">Gemini Live (uses credits)</option>
            </select>
          </label>
          <label>
            Seconds per line{" "}
            <input className="w-20 rounded-lg border-2 border-slate-400 p-1" type="number" min={0} step={0.5} value={pace} disabled={live} onChange={(e) => setPace(Number(e.target.value))} />
          </label>
        </div>
        <div className="flex gap-3">
          <BigButton tone="primary" disabled={live} onClick={() => start(scenarioId, backend, pace)}>
            Start call
          </BigButton>
          {state.phase !== "idle" && !live && <BigButton onClick={reset}>Clear</BigButton>}
        </div>
      </section>

      {state.error && <Banner tone="red" title="Problem">{state.error}</Banner>}

      {state.phase !== "idle" && (
        <section className="space-y-4 rounded-xl border-2 border-slate-300 bg-white p-4" aria-label="Call status">
          {state.notice && <p className="text-lg font-semibold text-green-800">{state.notice}</p>}
          {state.input && <p className="text-sm text-slate-600">Input: {INPUT_LABELS[state.input]}</p>}
          <RiskMeter score={state.score} level={state.level} />
          <CueBadges cues={state.cues} />

          {state.intervening ? (
            <Banner tone="red" title="You are safe. Hang up now.">
              The call is on hold. Listen for the whispered guidance. The caller cannot hear it.
            </Banner>
          ) : state.warning ? (
            <Banner tone="amber" title="Be careful: this call shows warning signs.">Do not share OTPs or move money.</Banner>
          ) : state.cooldown ? (
            <Banner tone="slate" title="Stopped. Warnings are paused for 3 minutes." />
          ) : (
            <Banner tone="green" title="Listening quietly. Nothing to worry about so far." />
          )}

          <div className="flex flex-wrap gap-3">
            <BigButton tone="danger" disabled={!live} onClick={() => send("hangup")}>Hang up</BigButton>
            <BigButton disabled={!live} onClick={() => send("not_a_scam")}>Not a scam / Stop</BigButton>
          </div>

          {state.phase === "ended" && (
            <Banner tone="slate" title={`Call over: ${state.outcome ?? "ended"} (highest risk ${state.maxScore})`}>
              Open the Family alert and Report tabs to see what was sent.
            </Banner>
          )}
          {state.latency && Object.keys(state.latency).length > 0 && (
            <dl className="grid grid-cols-2 gap-x-4 text-sm text-slate-700" aria-label="Timing">
              {TIMING_LABELS.filter(([key]) => state.latency?.[key] !== undefined).map(([key, label]) => (
                <div key={key} className="contents">
                  <dt>{label}</dt>
                  <dd className="font-mono">{((state.latency?.[key] ?? 0) / 1000).toFixed(1)} s</dd>
                </div>
              ))}
            </dl>
          )}
        </section>
      )}

      {state.lines.length > 0 && (
        <section className="rounded-xl border-2 border-slate-300 bg-white p-4" aria-label="Mock script">
          <h2 className="text-xl font-bold">Mock script</h2>
          <p className="text-sm text-slate-600">Synthetic test lines from the scenario file, shown for testing only. Nothing here is stored.</p>
          <ol className="mt-2 space-y-1">
            {state.lines.map((l) => (
              <li key={l.n} className={l.speaker === "caller" ? "font-semibold" : "text-slate-600"}>
                {l.speaker === "caller" ? "Caller" : "You"}: {l.text}
              </li>
            ))}
          </ol>
        </section>
      )}

      {state.log.length > 0 && (
        <details className="rounded-xl border-2 border-slate-300 bg-white p-4">
          <summary className="cursor-pointer text-lg font-semibold">Developer log ({state.log.length} events)</summary>
          <pre className="mt-2 overflow-x-auto text-sm">{state.log.join("\n")}</pre>
        </details>
      )}
    </div>
  );
}
