import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { CallState } from "../lib/callState";
import { Banner } from "../components/Banner";
import { Button } from "../components/ui";

export function Report({ state }: { state: CallState }) {
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const ready = state.phase === "ended" && state.sessionId !== null;

  useEffect(() => {
    if (!ready || !state.sessionId) return;
    api.report(state.sessionId).then((r) => { setText(r.report); setError(null); }).catch(() => setError("No report for this call."));
  }, [ready, state.sessionId]);

  if (!ready) return <Banner tone="slate" title="No report yet.">Finish a test call first.</Banner>;
  return (
    <div className="space-y-3">
      {error && <Banner tone="red" title={error} />}
      <p className="text-slate-400">Draft only. Fill in the bracketed parts, then call 1930 or file at cybercrime.gov.in.</p>
      <textarea aria-label="1930 report draft" className="h-80 w-full rounded-2xl border border-white/15 bg-slate-900 p-3 font-mono text-sm" value={text} onChange={(e) => setText(e.target.value)} />
      <Button tone="light" className="w-full" onClick={async () => { await navigator.clipboard.writeText(text); setCopied(true); setTimeout(() => setCopied(false), 1500); }}>
        {copied ? "Copied" : "Copy"}
      </Button>
    </div>
  );
}
