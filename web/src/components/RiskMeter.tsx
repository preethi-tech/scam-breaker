import type { RiskLevel } from "../lib/events";

const COLORS: Record<RiskLevel, string> = { low: "bg-green-600", medium: "bg-amber-500", high: "bg-red-600" };
const WORDS: Record<RiskLevel, string> = { low: "Low risk", medium: "Medium risk", high: "High risk" };

export function RiskMeter({ score, level }: { score: number; level: RiskLevel }) {
  return (
    <div role="meter" aria-valuenow={score} aria-valuemin={0} aria-valuemax={100} aria-label="Scam risk">
      <div className="flex items-baseline justify-between">
        <span className="text-4xl font-bold tabular-nums">{score}</span>
        <span className="text-lg font-semibold">{WORDS[level]}</span>
      </div>
      <div className="mt-2 h-4 w-full overflow-hidden rounded-full bg-slate-200">
        <div className={`h-full ${COLORS[level]}`} style={{ width: `${score}%` }} />
      </div>
    </div>
  );
}
