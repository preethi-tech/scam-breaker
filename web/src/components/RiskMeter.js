import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
const COLORS = { low: "bg-emerald-500", medium: "bg-amber-400", high: "bg-red-500" };
const WORDS = { low: "Low risk", medium: "Medium risk", high: "High risk" };
/** Three segments like the deck's wireframe, filled up to the current score. */
export function RiskMeter({ score, level }) {
    const segments = ["low", "medium", "high"];
    const lit = level === "high" ? 3 : level === "medium" ? 2 : score > 0 ? 1 : 0;
    return (_jsxs("div", { role: "meter", "aria-valuenow": score, "aria-valuemin": 0, "aria-valuemax": 100, "aria-label": "Scam risk", children: [_jsxs("div", { className: "flex items-baseline justify-between", children: [_jsx("span", { className: "text-slate-300", children: "Scam risk" }), _jsxs("span", { className: `font-semibold ${level === "high" ? "text-red-400" : level === "medium" ? "text-amber-300" : "text-emerald-300"}`, children: [WORDS[level], " \u00B7 ", _jsx("span", { className: "tabular-nums", children: score })] })] }), _jsx("div", { className: "mt-2 grid grid-cols-3 gap-1.5", children: segments.map((s, i) => (_jsx("div", { className: `h-2.5 rounded-full ${i < lit ? COLORS[s] : "bg-white/10"}` }, s))) })] }));
}
