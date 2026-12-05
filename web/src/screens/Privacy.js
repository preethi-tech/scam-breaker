import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useCallback, useEffect, useState } from "react";
import { api } from "../lib/api";
import { Banner } from "../components/Banner";
import { Button, Card } from "../components/ui";
export function Privacy({ refreshKey, onDeleted }) {
    const [summary, setSummary] = useState(null);
    const [contacts, setContacts] = useState([]);
    const [profile, setProfile] = useState({ name: "", phone: "", city: "" });
    const [draft, setDraft] = useState({ name: "", phone: "", relation: "" });
    const [confirming, setConfirming] = useState(false);
    const [message, setMessage] = useState(null);
    const load = useCallback(async () => {
        const [s, c, p] = await Promise.all([api.summary(), api.contacts(), api.profile()]);
        setSummary(s);
        setContacts(c);
        setProfile(p);
    }, []);
    useEffect(() => { load().catch(() => setMessage("Cannot reach the backend.")); }, [load, refreshKey]);
    const field = "mt-1 block min-h-11 w-full rounded-xl border border-white/15 bg-slate-900 p-2 text-white";
    return (_jsxs("div", { className: "space-y-4", children: [message && _jsx(Banner, { tone: "slate", title: message }), _jsxs(Card, { children: [_jsx("h3", { className: "text-lg font-bold", children: "What is stored" }), summary && (_jsxs("dl", { className: "mt-2 grid grid-cols-2 gap-2", children: [_jsx("dt", { children: "Audio stored" }), _jsx("dd", { className: "font-bold", children: summary.audio_stored === "none" ? "None" : summary.audio_stored }), _jsx("dt", { children: "Transcript stored" }), _jsx("dd", { className: "font-bold", children: summary.transcript_stored === "none" ? "None" : summary.transcript_stored }), _jsx("dt", { children: "Warning signs logged" }), _jsx("dd", { className: "font-bold", children: summary.cue_count }), _jsx("dt", { children: "Alerts" }), _jsx("dd", { className: "font-bold", children: summary.alert_count }), _jsx("dt", { children: "Calls" }), _jsx("dd", { className: "font-bold", children: summary.session_count })] })), !confirming ? (_jsx(Button, { tone: "danger", className: "mt-3 w-full", onClick: () => setConfirming(true), children: "Delete everything" })) : (_jsxs("div", { className: "mt-3 space-y-2", children: [_jsx("p", { className: "font-semibold", children: "Delete all logged warning signs, alerts and calls now?" }), _jsxs("div", { className: "flex gap-3", children: [_jsx(Button, { tone: "danger", onClick: async () => {
                                            const counts = await api.deleteEverything();
                                            setConfirming(false);
                                            setMessage(`Deleted ${counts.cue_logs} warning signs, ${counts.alerts} alerts, ${counts.sessions} calls.`);
                                            onDeleted();
                                            await load();
                                        }, children: "Yes, delete" }), _jsx(Button, { onClick: () => setConfirming(false), children: "Cancel" })] })] }))] }), _jsxs(Card, { children: [_jsx("h3", { className: "text-lg font-bold", children: "Who is told" }), _jsxs("ul", { className: "mt-2", children: [contacts.length === 0 && _jsx("li", { className: "text-slate-400", children: "No trusted contacts yet." }), contacts.map((c) => _jsxs("li", { children: [c.name, " (", c.relation || "contact", ") ", c.phone] }, c.id))] }), _jsxs("form", { className: "mt-3 grid gap-2", onSubmit: async (e) => {
                            e.preventDefault();
                            await api.addContact(draft);
                            setDraft({ name: "", phone: "", relation: "" });
                            await load();
                        }, children: [_jsxs("label", { children: ["Name", _jsx("input", { required: true, className: field, value: draft.name, onChange: (e) => setDraft({ ...draft, name: e.target.value }) })] }), _jsxs("label", { children: ["Phone", _jsx("input", { required: true, className: field, value: draft.phone, onChange: (e) => setDraft({ ...draft, phone: e.target.value }) })] }), _jsxs("label", { children: ["Relation", _jsx("input", { className: field, value: draft.relation, onChange: (e) => setDraft({ ...draft, relation: e.target.value }) })] }), _jsx(Button, { tone: "primary", type: "submit", children: "Add contact" })] })] }), _jsxs(Card, { children: [_jsx("h3", { className: "text-lg font-bold", children: "Your details (for the 1930 report)" }), _jsxs("form", { className: "mt-2 grid gap-2", onSubmit: async (e) => {
                            e.preventDefault();
                            setProfile(await api.saveProfile(profile));
                            setMessage("Details saved.");
                        }, children: [_jsxs("label", { children: ["Name", _jsx("input", { className: field, value: profile.name, onChange: (e) => setProfile({ ...profile, name: e.target.value }) })] }), _jsxs("label", { children: ["Phone", _jsx("input", { className: field, value: profile.phone, onChange: (e) => setProfile({ ...profile, phone: e.target.value }) })] }), _jsxs("label", { children: ["City", _jsx("input", { className: field, value: profile.city, onChange: (e) => setProfile({ ...profile, city: e.target.value }) })] }), _jsx(Button, { type: "submit", children: "Save details" })] })] })] }));
}
