import type { CallState } from "../lib/callState";
import { Banner } from "../components/Banner";
import { CueBadges } from "../components/CueBadges";

export function FamilyAlert({ state }: { state: CallState }) {
  const alert = state.alert;
  if (!alert) {
    return <Banner tone="slate" title="No family alert yet.">An alert is sent only when the call reaches high risk. Try the digital arrest scenario.</Banner>;
  }
  return (
    <div className="space-y-4">
      <Banner tone="red" title="Family alert">{alert.summary}</Banner>
      <CueBadges cues={alert.cueTypes} />
      <p className="text-slate-600">This alert contains warning-sign types only. It has no audio and no words from the call.</p>
      <div className="flex flex-wrap gap-3">
        {alert.contacts.length === 0 && <p className="text-lg">No trusted contacts yet. Add one on the Privacy tab, then run the call again.</p>}
        {alert.contacts.map((c) => (
          <a key={c.phone} href={`tel:${c.phone}`} className="min-h-12 rounded-xl bg-slate-900 px-5 py-3 text-lg font-semibold text-white">
            Call {c.name}
          </a>
        ))}
        <a href="tel:1930" className="min-h-12 rounded-xl border-2 border-slate-800 px-5 py-3 text-lg font-semibold">Call 1930 (cybercrime)</a>
      </div>
    </div>
  );
}
