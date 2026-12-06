import { useState } from "react";
import { Button, Card, Segmented } from "../components/ui";
import { loadSettings, RECENT_MS, saveSettings, type ProtectionSettings, type SavedContact } from "../lib/protection";

const DAY_MS = 24 * 60 * 60 * 1000;

/** Which calls ScamBreaker listens to, and the saved contacts it leaves alone. All of it stays on this phone. */
export function ProtectionSettingsScreen() {
  const [settings, setSettings] = useState<ProtectionSettings>(() => loadSettings());
  const [name, setName] = useState("");
  const [number, setNumber] = useState("");
  const [savedLongAgo, setSavedLongAgo] = useState(true);

  const update = (next: ProtectionSettings) => {
    saveSettings(next);
    setSettings(next);
  };
  const add = () => {
    // A demo phone has no contact book with history, so the person adding the contact says when it was saved.
    const savedAt = savedLongAgo ? Date.now() - 30 * DAY_MS : Date.now();
    const contact: SavedContact = { id: crypto.randomUUID(), name: name.trim(), number: number.trim(), savedAt };
    update({ ...settings, contacts: [...settings.contacts, contact] });
    setName("");
    setNumber("");
  };
  const remove = (id: string) => update({ ...settings, contacts: settings.contacts.filter((c) => c.id !== id) });
  const recent = (c: SavedContact) => Date.now() - c.savedAt < RECENT_MS;
  const field = "mt-1 block min-h-11 w-full rounded-xl border border-white/15 bg-slate-900 p-2 text-white";

  return (
    <div className="space-y-4">
      <Card className="space-y-3">
        <h3 className="text-lg font-bold">Which calls to protect</h3>
        <Segmented label="Which calls to protect" value={settings.mode}
          options={[{ value: "unknown", label: "Unknown numbers" }, { value: "all", label: "All calls" }]}
          onChange={(mode) => update({ ...settings, mode })} />
        <p className="text-slate-300">
          {settings.mode === "unknown"
            ? "Recommended. ScamBreaker does not listen to your saved contacts, except ones saved in the last 7 days: scammers often ask you to save their number. You can still protect any call while it is on."
            : "ScamBreaker listens to every call, including your family and friends."}
        </p>
      </Card>

      <Card className="space-y-3">
        <h3 className="text-lg font-bold">Saved contacts</h3>
        <p className="text-sm text-slate-400">
          They stay on this phone. ScamBreaker's server is never sent your contacts, only whether to protect the call.
          On a real phone this is your contact book.
        </p>
        {settings.contacts.length === 0 && <p className="text-slate-300">None yet.</p>}
        <ul className="space-y-2">
          {settings.contacts.map((c) => (
            <li key={c.id} className="flex items-center justify-between gap-2 rounded-2xl bg-white/5 px-3 py-2">
              <div>
                <p className="font-semibold">{c.name || c.number}</p>
                <p className="text-sm text-slate-400">{c.number}{recent(c) ? " · saved this week: still protected" : ""}</p>
              </div>
              <Button className="min-h-10 px-3 py-1 text-sm" onClick={() => remove(c.id)}>Remove</Button>
            </li>
          ))}
        </ul>
        <label className="block">Name<input className={field} value={name} onChange={(e) => setName(e.target.value.slice(0, 40))} /></label>
        <label className="block">Number
          <input className={field} inputMode="tel" placeholder="+91 98765 43210" value={number}
            onChange={(e) => setNumber(e.target.value.slice(0, 20))} />
        </label>
        <label className="flex items-center gap-2">
          <input type="checkbox" className="h-5 w-5" checked={savedLongAgo} onChange={(e) => setSavedLongAgo(e.target.checked)} />
          Saved more than a week ago
        </label>
        <Button className="w-full" disabled={number.replace(/\D/g, "").length < 6} onClick={add}>Add contact</Button>
      </Card>
    </div>
  );
}
