import type { CallState } from "../lib/callState";
import { Banner } from "../components/Banner";
import { CueBadges } from "../components/CueBadges";

export function FamilyAlert({ state }: { state: CallState }) {
  const alert = state.alert;
  if (!alert) {
    return <Banner tone="slate" title="No family alert for this call.">An alert is sent only when a call reaches high risk.</Banner>;
  }
  return (
    <div className="space-y-4">
      <Banner tone="red" title="What your family receives">{alert.summary}</Banner>
      <CueBadges cues={alert.cueTypes} />
      <p className="text-sm text-slate-400">Warning-sign types only. No audio and no words from the call.</p>
      <div className="grid gap-2">
        {alert.contacts.length === 0 && <p>No trusted contacts yet. Add one under Privacy &amp; data in the menu.</p>}
        {alert.contacts.map((c) => (
          <a key={c.phone} href={`tel:${c.phone}`} className="min-h-12 rounded-2xl bg-white px-5 py-3 text-center font-semibold text-slate-950">
            Call {c.name}
          </a>
        ))}
        <a href="tel:1930" className="min-h-12 rounded-2xl border border-white/15 px-5 py-3 text-center font-semibold">Call 1930 (cybercrime)</a>
      </div>
    </div>
  );
}
