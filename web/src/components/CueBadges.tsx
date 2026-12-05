import { CUE_LABELS } from "../lib/events";

export function CueBadges({ cues }: { cues: string[] }) {
  if (cues.length === 0) return <p className="text-slate-500">No warning signs heard.</p>;
  return (
    <ul className="flex flex-wrap gap-2">
      {cues.map((cue) => (
        <li key={cue} className="rounded-full border-2 border-slate-800 bg-white px-3 py-1 text-base font-semibold">
          {CUE_LABELS[cue] ?? cue}
        </li>
      ))}
    </ul>
  );
}
