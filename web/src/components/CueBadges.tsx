import { cueLabel } from "../lib/events";

export function CueBadges({ cues }: { cues: string[] }) {
  if (cues.length === 0) return <p className="text-slate-400">No warning signs heard.</p>;
  return (
    <ul className="flex flex-wrap gap-2">
      {cues.map((cue) => (
        <li key={cue} className="rounded-full border border-red-500/40 bg-red-500/10 px-3 py-1 text-sm font-semibold text-red-200">
          {cueLabel(cue)}
        </li>
      ))}
    </ul>
  );
}
