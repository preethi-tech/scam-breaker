import type { RiskLevel } from "../lib/events";

const COLORS: Record<RiskLevel, string> = { low: "bg-emerald-500", medium: "bg-amber-400", high: "bg-red-500" };
const WORDS: Record<RiskLevel, string> = { low: "Low risk", medium: "Medium risk", high: "High risk" };

/** Three segments like the deck's wireframe, filled up to the current score. */
export function RiskMeter({ score, level }: { score: number; level: RiskLevel }) {
  const segments: RiskLevel[] = ["low", "medium", "high"];
  const lit = level === "high" ? 3 : level === "medium" ? 2 : score > 0 ? 1 : 0;
  return (
    <div role="meter" aria-valuenow={score} aria-valuemin={0} aria-valuemax={100} aria-label="Scam risk">
      <div className="flex items-baseline justify-between">
        <span className="text-slate-300">Scam risk</span>
        <span className={`font-semibold ${level === "high" ? "text-red-400" : level === "medium" ? "text-amber-300" : "text-emerald-300"}`}>
          {WORDS[level]} · <span className="tabular-nums">{score}</span>
        </span>
      </div>
      <div className="mt-2 grid grid-cols-3 gap-1.5">
        {segments.map((s, i) => (
          <div key={s} className={`h-2.5 rounded-full ${i < lit ? COLORS[s] : "bg-white/10"}`} />
        ))}
      </div>
    </div>
  );
}
