import { FirebaseError } from "firebase/app";
import { useEffect, useState } from "react";
import { type Backend, useCall } from "./lib/useCall";
import type { TestMode } from "./lib/callState";
import { Button, Icon, Segmented, Sheet } from "./components/ui";
import { CallTab } from "./screens/CallTab";
import { FamilyAlert } from "./screens/FamilyAlert";
import { MicTab } from "./screens/MicTab";
import { hasOnboarded, Onboarding } from "./screens/Onboarding";
import { Privacy } from "./screens/Privacy";
import { ProtectionSettingsScreen } from "./screens/ProtectionSettings";
import { RecordingTab } from "./screens/RecordingTab";
import { Report } from "./screens/Report";
import { hasFirebaseConfig, initializeFirebase } from "./firebase";

const JOIN_CODE = new URLSearchParams(window.location.search).get("join")?.replace(/\D/g, "").slice(0, 6) ?? "";
const DEV_KEY = "scambreaker.developer";
type SheetName = "menu" | "protection" | "privacy" | "family" | "report" | "developer" | null;

export default function App() {
  const [tab, setTab] = useState<TestMode>("call");
  const [sheet, setSheet] = useState<SheetName>(null);
  const [signIn, setSignIn] = useState<"pending" | "signed-in" | "signed-out" | "failed">("pending");
  const [signInError, setSignInError] = useState("");
  const [developer, setDeveloper] = useState(() => localStorage.getItem(DEV_KEY) === "1");
  const [backend, setBackend] = useState<Backend>("gemini");
  const [pace, setPace] = useState(1.5);
  const [onboarding, setOnboarding] = useState(() => !hasOnboarded());
  const controls = useCall();
  const { state } = controls;
  const busy = state.phase === "connecting" || state.phase === "running";

  useEffect(() => {
    initializeFirebase().then(
      () => setSignIn(hasFirebaseConfig ? "signed-in" : "signed-out"),
      (error: unknown) => {
        console.error("Firebase sign-in failed", error);
        setSignInError(error instanceof FirebaseError ? error.code : String(error));
        setSignIn("failed");
      },
    );
  }, []);

  const toggleDeveloper = () => {
    localStorage.setItem(DEV_KEY, developer ? "0" : "1");
    if (developer) setBackend("gemini");
    setDeveloper(!developer);
  };
  const summary = { onFamily: () => setSheet("family"), onReport: () => setSheet("report"), onAgain: controls.reset };

  if (signIn === "pending" || signIn === "failed") {
    return (
      <Shell onMenu={null}>
        <p className="text-slate-300" role="status">
          {signIn === "pending"
            ? "Signing in…"
            : `Sign-in failed (${signInError}). In the Firebase console, open Authentication, click Get started, then enable Anonymous under Sign-in method. Reload after that.`}
        </p>
      </Shell>
    );
  }

  if (onboarding) {
    return <Shell onMenu={null}><Onboarding onDone={() => setOnboarding(false)} /></Shell>;
  }

  const switchTab = (next: TestMode) => {
    if (busy && state.mode !== next) return; // one test at a time
    setTab(next);
  };
  const tabs = (["call", "recording", "mic"] as const).map((value) => ({
    value,
    label: { call: "Call", recording: "Recording", mic: "Mic" }[value],
    dot: busy && state.mode === value,
  }));

  return (
    <Shell onMenu={() => setSheet("menu")}>
      <Segmented label="Ways to test" options={tabs} value={tab} onChange={switchTab} />
      {busy && state.mode !== tab && (
        <p className="text-center text-sm text-amber-300">A test is running in another tab. End it to start a new one.</p>
      )}
      <main className="pt-2">
        {tab === "call" && <CallTab controls={controls} backend={backend} initialCode={JOIN_CODE} summary={summary} />}
        {tab === "recording" && <RecordingTab controls={controls} backend={backend} pace={pace} summary={summary} />}
        {tab === "mic" && <MicTab controls={controls} backend={backend} summary={summary} />}
      </main>

      {sheet === "menu" && (
        <Sheet title="Menu" onClose={() => setSheet(null)}>
          <div className="grid gap-2">
            <Button onClick={() => { setSheet(null); setOnboarding(true); }}>How it works</Button>
            <Button onClick={() => setSheet("protection")}>Which calls are protected</Button>
            <Button onClick={() => setSheet("privacy")}>Privacy &amp; data</Button>
            <Button onClick={() => setSheet("family")} disabled={!state.alert}>Family alert (last call)</Button>
            <Button onClick={() => setSheet("report")} disabled={state.phase !== "ended"}>1930 report (last call)</Button>
            <Button onClick={toggleDeveloper}>Developer mode: {developer ? "on" : "off"}</Button>
            {developer && <Button onClick={() => setSheet("developer")}>Developer settings &amp; log</Button>}
            <p className="pt-2 text-center text-sm text-slate-400">
              {signIn === "signed-in" ? "Signed in anonymously." : "Not signed in (no Firebase config)."} Prototype: no phone network is involved.
            </p>
          </div>
        </Sheet>
      )}
      {sheet === "protection" && <Sheet title="Which calls are protected" onClose={() => setSheet(null)}><ProtectionSettingsScreen /></Sheet>}
      {sheet === "privacy" && <Sheet title="Privacy & data" onClose={() => setSheet(null)}><Privacy refreshKey={state.phase} onDeleted={controls.reset} /></Sheet>}
      {sheet === "family" && <Sheet title="Family alert" onClose={() => setSheet(null)}><FamilyAlert state={state} /></Sheet>}
      {sheet === "report" && <Sheet title="1930 report draft" onClose={() => setSheet(null)}><Report state={state} /></Sheet>}
      {sheet === "developer" && (
        <Sheet title="Developer" onClose={() => setSheet(null)}>
          <div className="space-y-3">
            <label className="flex items-center justify-between gap-3">
              Guardian
              <select className="min-h-11 rounded-xl border border-white/15 bg-slate-900 px-3" value={backend} disabled={busy}
                onChange={(e) => setBackend(e.target.value as Backend)}>
                <option value="gemini">Gemini Live (uses credits)</option>
                <option value="scripted">Scripted (offline, recordings only)</option>
              </select>
            </label>
            <label className="flex items-center justify-between gap-3">
              Seconds between test-call lines
              <input className="min-h-11 w-24 rounded-xl border border-white/15 bg-slate-900 px-3" type="number" min={0} step={0.5}
                value={pace} disabled={busy} onChange={(e) => setPace(Number(e.target.value))} />
            </label>
            <p className="text-xs text-slate-500">The scripted guardian replays labelled cues and ignores audio, so it only works for test calls.</p>
            <h3 className="pt-2 font-semibold">Event log ({state.log.length})</h3>
            <pre className="max-h-80 overflow-auto rounded-2xl bg-black/40 p-3 text-xs">{state.log.join("\n") || "No events yet."}</pre>
          </div>
        </Sheet>
      )}
    </Shell>
  );
}

function Shell({ onMenu, children }: { onMenu: (() => void) | null; children: React.ReactNode }) {
  return (
    <div className="min-h-screen bg-[radial-gradient(ellipse_at_top,_#1e1b4b_0%,_#0b1020_55%,_#05070f_100%)] text-white">
      <div className="mx-auto max-w-md space-y-4 px-4 pb-10 pt-5">
        <header className="flex items-center gap-3">
          <div className="grid h-12 w-12 place-items-center rounded-2xl bg-gradient-to-b from-blue-500 to-blue-700">
            <Icon name="shield" className="h-7 w-7 text-white" />
          </div>
          <div className="flex-1">
            <p className="text-2xl font-bold leading-tight">Scam Breaker</p>
            <p className="text-sm text-slate-400">Real-time call protection</p>
          </div>
          {onMenu && (
            <button onClick={onMenu} aria-label="Menu" className="grid h-12 w-12 place-items-center rounded-full bg-white/10">
              <Icon name="menu" />
            </button>
          )}
        </header>
        {children}
      </div>
    </div>
  );
}
