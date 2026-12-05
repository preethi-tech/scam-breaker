import { FirebaseError } from "firebase/app";
import { useEffect, useState } from "react";
import { useCall } from "./lib/useCall";
import { Caller } from "./screens/Caller";
import { FamilyAlert } from "./screens/FamilyAlert";
import { LiveCall } from "./screens/LiveCall";
import { Privacy } from "./screens/Privacy";
import { Report } from "./screens/Report";
import { hasFirebaseConfig, initializeFirebase } from "./firebase";

const TABS = ["Live call", "Family alert", "Privacy", "Report", "Caller"] as const;
type Tab = (typeof TABS)[number];
const JOIN_CODE = new URLSearchParams(window.location.search).get("join")?.replace(/\D/g, "").slice(0, 6) ?? "";

export default function App() {
  const [tab, setTab] = useState<Tab>(JOIN_CODE ? "Caller" : "Live call");
  const [signIn, setSignIn] = useState<"pending" | "signed-in" | "signed-out" | "failed">("pending");
  const [signInError, setSignInError] = useState("");
  const call = useCall();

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

  if (signIn === "pending" || signIn === "failed") {
    return (
      <div className="mx-auto max-w-3xl p-4">
        <h1 className="text-3xl font-bold">ScamBreaker</h1>
        <p className="text-slate-600" role="status">
          {signIn === "pending"
            ? "Signing in..."
            : `Sign-in failed (${signInError}). In the Firebase console, open Authentication, click Get started, then enable Anonymous under Sign-in method. Reload after that.`}
        </p>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-3xl p-4">
      <header className="mb-4">
        <h1 className="text-3xl font-bold">ScamBreaker</h1>
        <p className="text-slate-600">Prototype. Mock calls and live two-device demo calls; no phone network is involved.</p>
        <p className="text-sm text-slate-500">
          {signIn === "signed-in" ? "Signed in anonymously." : "Not signed in (no Firebase config)."}
        </p>
      </header>
      <nav className="mb-4 flex flex-wrap gap-2" aria-label="Screens">
        {TABS.map((t) => (
          <button
            key={t}
            aria-current={tab === t ? "page" : undefined}
            onClick={() => setTab(t)}
            className={`min-h-12 rounded-xl px-4 py-2 text-lg font-semibold ${tab === t ? "bg-slate-900 text-white" : "border-2 border-slate-800 bg-white"}`}
          >
            {t}
            {t === "Family alert" && call.state.alert && " •"}
          </button>
        ))}
      </nav>
      {tab === "Live call" && <LiveCall {...call} />}
      {tab === "Family alert" && <FamilyAlert state={call.state} />}
      {tab === "Privacy" && <Privacy refreshKey={call.state.phase} onDeleted={call.reset} />}
      {tab === "Report" && <Report state={call.state} />}
      {tab === "Caller" && <Caller initialCode={JOIN_CODE} />}
    </div>
  );
}
