import type { ReactNode } from "react";

const TONES = {
  amber: "border-amber-400/50 bg-amber-950/40 text-amber-100",
  red: "border-red-500/60 bg-red-950/50 text-red-100",
  green: "border-emerald-500/40 bg-emerald-950/30 text-emerald-100",
  slate: "border-white/10 bg-white/5 text-slate-100",
};

export function Banner({ tone, title, children }: { tone: keyof typeof TONES; title: string; children?: ReactNode }) {
  return (
    <div role="status" className={`rounded-2xl border p-4 ${TONES[tone]}`}>
      <p className="text-lg font-bold">{title}</p>
      {children && <div className="mt-1">{children}</div>}
    </div>
  );
}
