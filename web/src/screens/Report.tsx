import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { CallState } from "../lib/callState";
import { Banner } from "../components/Banner";
import { Button } from "../components/ui";

export function Report({ state }: { state: CallState }) {
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [family, setFamily] = useState("");
  const [copied, setCopied] = useState<"" | "report" | "family">("");
  const ready = state.phase === "ended" && state.sessionId !== null;

  useEffect(() => {
    if (!ready || !state.sessionId) return;
    api.report(state.sessionId).then((r) => { setText(r.report); setFamily(r.family_message); setError(null); }).catch(() => setError("No report for this call."));
  }, [ready, state.sessionId]);

  const copy = async (value: string, which: "report" | "family") => {
    await navigator.clipboard.writeText(value);
    setCopied(which);
    setTimeout(() => setCopied(""), 1500);
  };

  if (!ready) return <Banner tone="slate" title="No report yet.">Finish a test call first.</Banner>;
  return (
    <div className="space-y-3">
      {error && <Banner tone="red" title={error} />}
      <p className="text-slate-400">Draft only. Fill in the bracketed parts, then call 1930 or file at cybercrime.gov.in.</p>
      <textarea aria-label="1930 report draft" className="h-80 w-full rounded-2xl border border-white/15 bg-slate-900 p-3 font-mono text-sm" value={text} onChange={(e) => setText(e.target.value)} />
      <Button tone="light" className="w-full" onClick={() => copy(text, "report")}>
        {copied === "report" ? "Copied" : "Copy"}
      </Button>
      {family && (
        <section className="space-y-2 pt-2">
          <h2 className="text-lg font-semibold">Message for your family</h2>
          <textarea aria-label="Message for family" className="h-28 w-full rounded-2xl border border-white/15 bg-slate-900 p-3 text-sm" value={family} onChange={(e) => setFamily(e.target.value)} />
          <Button tone="light" className="w-full" onClick={() => copy(family, "family")}>
            {copied === "family" ? "Copied" : "Copy message"}
          </Button>
        </section>
      )}
    </div>
  );
}
