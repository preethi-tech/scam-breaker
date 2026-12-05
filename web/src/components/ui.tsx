import type { ButtonHTMLAttributes, ReactNode } from "react";
import type { LiveLanguage } from "../lib/useCall";

const PATHS = {
  shield: "M12 2 4 5v6c0 5 3.4 9.4 8 11 4.6-1.6 8-6 8-11V5l-8-3Z",
  mic: "M12 15a3 3 0 0 0 3-3V6a3 3 0 1 0-6 0v6a3 3 0 0 0 3 3Zm5-3a5 5 0 0 1-10 0M12 17v4m-3 0h6",
  micOff: "M3 3l18 18M9 9v3a3 3 0 0 0 5.1 2.1M15 9.3V6a3 3 0 0 0-5.9-.8M17 12a5 5 0 0 1-.9 2.9M7 12a5 5 0 0 0 7.5 4.3M12 17v4m-3 0h6",
  phoneOff: "M3 13.5c4.8-4.7 13.2-4.7 18 0l-2.4 2.4-3.6-1.2v-2.4a12 12 0 0 0-6 0v2.4l-3.6 1.2Z",
  check: "M5 12.5 10 17 19 7",
  menu: "M4 7h16M4 12h16M4 17h16",
  close: "M6 6l12 12M18 6 6 18",
  upload: "M12 16V4m0 0-4 4m4-4 4 4M5 16v3h14v-3",
  play: "M8 5v14l11-7Z",
  stop: "M7 7h10v10H7Z",
  user: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm-7 9a7 7 0 0 1 14 0",
  alert: "M12 3 2 20h20L12 3Zm0 6v5m0 3v.5",
  wave: "M3 12h2m2-4v8m4-11v14m4-10v6m4-8v10m2-5h1",
} as const;

export type IconName = keyof typeof PATHS;

export function Icon({ name, className = "h-6 w-6" }: { name: IconName; className?: string }) {
  const filled = name === "play" || name === "stop";
  return (
    <svg viewBox="0 0 24 24" className={className} aria-hidden="true" fill={filled ? "currentColor" : "none"}
      stroke="currentColor" strokeWidth={filled ? 0 : 2} strokeLinecap="round" strokeLinejoin="round">
      <path d={PATHS[name]} />
    </svg>
  );
}

export function Card({ children, className = "", tone = "plain" }: { children: ReactNode; className?: string; tone?: "plain" | "red" | "amber" | "green" }) {
  const look = {
    plain: "border-white/10 bg-white/5",
    red: "border-red-500/60 bg-red-950/50",
    amber: "border-amber-400/50 bg-amber-950/40",
    green: "border-emerald-500/40 bg-emerald-950/30",
  }[tone];
  return <section className={`rounded-3xl border p-4 ${look} ${className}`}>{children}</section>;
}

type ButtonTone = "primary" | "light" | "danger" | "ghost";
export function Button({ tone = "ghost", className = "", ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { tone?: ButtonTone }) {
  const look = {
    primary: "bg-gradient-to-r from-blue-600 to-violet-600 text-white",
    light: "bg-white text-slate-950",
    danger: "bg-red-600 text-white",
    ghost: "border border-white/15 bg-white/5 text-white",
  }[tone];
  return (
    <button {...rest}
      className={`min-h-12 rounded-2xl px-5 py-3 text-base font-semibold transition active:scale-[0.98] disabled:opacity-40 ${look} ${className}`} />
  );
}

/** A round call-screen button with a label underneath, like a phone dialer. */
export function RoundButton({ icon, label, tone = "ghost", active = false, ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { icon: IconName; label: string; tone?: "ghost" | "danger"; active?: boolean }) {
  const look = tone === "danger" ? "bg-red-600 text-white" : active ? "bg-white text-slate-950" : "bg-white/10 text-white";
  return (
    <div className="flex flex-col items-center gap-1">
      <button {...rest} aria-label={label} aria-pressed={tone === "ghost" ? active : undefined}
        className={`grid h-16 w-16 place-items-center rounded-full transition active:scale-95 disabled:opacity-40 ${look}`}>
        <Icon name={icon} className="h-7 w-7" />
      </button>
      <span className="text-sm text-slate-300">{label}</span>
    </div>
  );
}

export function Segmented<T extends string>({ options, value, onChange, label }:
  { options: readonly { value: T; label: string; dot?: boolean }[]; value: T; onChange: (v: T) => void; label: string }) {
  return (
    <div role="tablist" aria-label={label} className="grid auto-cols-fr grid-flow-col gap-1 rounded-2xl bg-white/5 p-1">
      {options.map((o) => (
        <button key={o.value} role="tab" aria-selected={value === o.value} onClick={() => onChange(o.value)}
          className={`min-h-11 rounded-xl px-3 text-base font-semibold transition ${value === o.value ? "bg-white text-slate-950" : "text-slate-300"}`}>
          {o.label}{o.dot && <span className="ml-1 inline-block h-2 w-2 rounded-full bg-red-500 align-middle" aria-label="active" />}
        </button>
      ))}
    </div>
  );
}

export const LANGUAGES: { value: LiveLanguage; label: string }[] = [
  { value: "en", label: "English" },
  { value: "hi", label: "हिन्दी" },
  { value: "ta", label: "தமிழ்" },
];

export function LanguagePicker({ value, onChange, disabled }: { value: LiveLanguage; onChange: (v: LiveLanguage) => void; disabled?: boolean }) {
  return (
    <label className="flex items-center justify-between gap-3 text-slate-300">
      <span>Warning language</span>
      <select value={value} disabled={disabled} onChange={(e) => onChange(e.target.value as LiveLanguage)}
        className="min-h-11 rounded-xl border border-white/15 bg-slate-900 px-3 text-white">
        {LANGUAGES.map((l) => <option key={l.value} value={l.value}>{l.label}</option>)}
      </select>
    </label>
  );
}

/** A panel that slides up over the screen: Privacy, family alert, report, developer settings. */
export function Sheet({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  return (
    <div className="fixed inset-0 z-20 flex items-end justify-center bg-black/60 sm:items-center" role="dialog" aria-modal="true" aria-label={title}>
      <div className="max-h-[92vh] w-full max-w-md overflow-y-auto rounded-t-3xl border border-white/10 bg-slate-950 p-4 sm:rounded-3xl">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-xl font-bold">{title}</h2>
          <button onClick={onClose} aria-label="Close" className="grid h-11 w-11 place-items-center rounded-full bg-white/10">
            <Icon name="close" />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

/** Animated bars that move with the input level (0 to 1); still when silent. */
export function LevelBars({ level, bars = 9 }: { level: number; bars?: number }) {
  return (
    <div className="flex h-10 items-center gap-1" aria-hidden="true">
      {Array.from({ length: bars }, (_, i) => {
        const shape = 0.35 + 0.65 * Math.sin(((i + 1) / (bars + 1)) * Math.PI);
        const height = 12 + Math.round(28 * shape * Math.max(0.08, level));
        return <span key={i} className="w-1.5 rounded-full bg-gradient-to-b from-sky-400 to-fuchsia-500 transition-all duration-100" style={{ height }} />;
      })}
    </div>
  );
}

export function formatClock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}
