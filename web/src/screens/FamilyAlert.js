import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { Banner } from "../components/Banner";
import { CueBadges } from "../components/CueBadges";
export function FamilyAlert({ state }) {
    const alert = state.alert;
    if (!alert) {
        return _jsx(Banner, { tone: "slate", title: "No family alert for this call.", children: "An alert is sent only when a call reaches high risk." });
    }
    return (_jsxs("div", { className: "space-y-4", children: [_jsx(Banner, { tone: "red", title: "What your family receives", children: alert.summary }), _jsx(CueBadges, { cues: alert.cueTypes }), _jsx("p", { className: "text-sm text-slate-400", children: "Warning-sign types only. No audio and no words from the call." }), _jsxs("div", { className: "grid gap-2", children: [alert.contacts.length === 0 && _jsx("p", { children: "No trusted contacts yet. Add one under Privacy & data in the menu." }), alert.contacts.map((c) => (_jsxs("a", { href: `tel:${c.phone}`, className: "min-h-12 rounded-2xl bg-white px-5 py-3 text-center font-semibold text-slate-950", children: ["Call ", c.name] }, c.phone))), _jsx("a", { href: "tel:1930", className: "min-h-12 rounded-2xl border border-white/15 px-5 py-3 text-center font-semibold", children: "Call 1930 (cybercrime)" })] })] }));
}
