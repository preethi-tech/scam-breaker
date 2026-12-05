import { jsx as _jsx } from "react/jsx-runtime";
import { cueLabel } from "../lib/events";
export function CueBadges({ cues }) {
    if (cues.length === 0)
        return _jsx("p", { className: "text-slate-400", children: "No warning signs heard." });
    return (_jsx("ul", { className: "flex flex-wrap gap-2", children: cues.map((cue) => (_jsx("li", { className: "rounded-full border border-red-500/40 bg-red-500/10 px-3 py-1 text-sm font-semibold text-red-200", children: cueLabel(cue) }, cue))) }));
}
