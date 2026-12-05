import type { ReactNode } from "react";

const TONES = {
  amber: "border-amber-600 bg-amber-100 text-amber-950",
  red: "border-red-700 bg-red-100 text-red-950",
  green: "border-green-700 bg-green-100 text-green-950",
  slate: "border-slate-400 bg-slate-100 text-slate-900",
};

export function Banner({ tone, title, children }: { tone: keyof typeof TONES; title: string; children?: ReactNode }) {
  return (
    <div role="status" className={`rounded-xl border-2 p-4 ${TONES[tone]}`}>
      <p className="text-xl font-bold">{title}</p>
      {children && <div className="mt-1 text-lg">{children}</div>}
    </div>
  );
}

export function BigButton(props: React.ButtonHTMLAttributes<HTMLButtonElement> & { tone?: "primary" | "danger" | "plain" }) {
  const { tone = "plain", className = "", ...rest } = props;
  const look = {
    primary: "bg-slate-900 text-white",
    danger: "bg-red-700 text-white",
    plain: "border-2 border-slate-800 bg-white text-slate-900",
  }[tone];
  return (
    <button
      {...rest}
      className={`min-h-12 rounded-xl px-5 py-3 text-lg font-semibold disabled:opacity-40 ${look} ${className}`}
    />
  );
}
