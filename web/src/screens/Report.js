import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { Banner } from "../components/Banner";
import { Button } from "../components/ui";
export function Report({ state }) {
    const [text, setText] = useState("");
    const [error, setError] = useState(null);
    const [copied, setCopied] = useState(false);
    const ready = state.phase === "ended" && state.sessionId !== null;
    useEffect(() => {
        if (!ready || !state.sessionId)
            return;
        api.report(state.sessionId).then((r) => { setText(r.report); setError(null); }).catch(() => setError("No report for this call."));
    }, [ready, state.sessionId]);
    if (!ready)
        return _jsx(Banner, { tone: "slate", title: "No report yet.", children: "Finish a test call first." });
    return (_jsxs("div", { className: "space-y-3", children: [error && _jsx(Banner, { tone: "red", title: error }), _jsx("p", { className: "text-slate-400", children: "Draft only. Fill in the bracketed parts, then call 1930 or file at cybercrime.gov.in." }), _jsx("textarea", { "aria-label": "1930 report draft", className: "h-80 w-full rounded-2xl border border-white/15 bg-slate-900 p-3 font-mono text-sm", value: text, onChange: (e) => setText(e.target.value) }), _jsx(Button, { tone: "light", className: "w-full", onClick: async () => { await navigator.clipboard.writeText(text); setCopied(true); setTimeout(() => setCopied(false), 1500); }, children: copied ? "Copied" : "Copy" })] }));
}
