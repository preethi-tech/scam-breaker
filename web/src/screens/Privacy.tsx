import { useCallback, useEffect, useState } from "react";
import { api, type Contact, type Profile, type Summary } from "../lib/api";
import { Banner } from "../components/Banner";
import { Button, Card } from "../components/ui";
import { clearSettings } from "../lib/protection";

export function Privacy({ refreshKey, onDeleted }: { refreshKey: unknown; onDeleted: () => void }) {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [contacts, setContacts] = useState<Contact[]>([]);
  const [profile, setProfile] = useState<Profile>({ name: "", phone: "", city: "" });
  const [draft, setDraft] = useState<Contact>({ name: "", phone: "", relation: "" });
  const [confirming, setConfirming] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [s, c, p] = await Promise.all([api.summary(), api.contacts(), api.profile()]);
    setSummary(s);
    setContacts(c);
    setProfile(p);
  }, []);
  useEffect(() => { load().catch(() => setMessage("Cannot reach the backend.")); }, [load, refreshKey]);

  const field = "mt-1 block min-h-11 w-full rounded-xl border border-white/15 bg-slate-900 p-2 text-white";
  return (
    <div className="space-y-4">
      {message && <Banner tone="slate" title={message} />}
      <Card>
        <h3 className="text-lg font-bold">What is stored</h3>
        {summary && (
          <dl className="mt-2 grid grid-cols-2 gap-2">
            <dt>Audio stored</dt><dd className="font-bold">{summary.audio_stored === "none" ? "None" : summary.audio_stored}</dd>
            <dt>Transcript stored</dt><dd className="font-bold">{summary.transcript_stored === "none" ? "None" : summary.transcript_stored}</dd>
            <dt>Warning signs logged</dt><dd className="font-bold">{summary.cue_count}</dd>
            <dt>Alerts</dt><dd className="font-bold">{summary.alert_count}</dd>
            <dt>Calls</dt><dd className="font-bold">{summary.session_count}</dd>
          </dl>
        )}
        {!confirming ? (
          <Button tone="danger" className="mt-3 w-full" onClick={() => setConfirming(true)}>Delete everything</Button>
        ) : (
          <div className="mt-3 space-y-2">
            <p className="font-semibold">
              Delete all calls, warning signs, alerts, trusted contacts, your details and the saved contacts on this
              phone now? This cannot be undone.
            </p>
            <div className="flex gap-3">
              <Button tone="danger" onClick={async () => {
                const counts = await api.deleteEverything();
                clearSettings();
                setConfirming(false);
                setMessage(
                  `Deleted ${counts.sessions} calls, ${counts.cue_logs} warning signs, ${counts.alerts} alerts, ` +
                  `${counts.contacts} trusted contacts${counts.profile ? " and your details" : ""}.`,
                );
                onDeleted();
                await load();
              }}>Yes, delete</Button>
              <Button onClick={() => setConfirming(false)}>Cancel</Button>
            </div>
          </div>
        )}
      </Card>

      <Card>
        <h3 className="text-lg font-bold">Who is told</h3>
        <ul className="mt-2">
          {contacts.length === 0 && <li className="text-slate-400">No trusted contacts yet.</li>}
          {contacts.map((c) => <li key={c.id}>{c.name} ({c.relation || "contact"}) {c.phone}</li>)}
        </ul>
        <form className="mt-3 grid gap-2" onSubmit={async (e) => {
          e.preventDefault();
          await api.addContact(draft);
          setDraft({ name: "", phone: "", relation: "" });
          await load();
        }}>
          <label>Name<input required className={field} value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></label>
          <label>Phone<input required className={field} value={draft.phone} onChange={(e) => setDraft({ ...draft, phone: e.target.value })} /></label>
          <label>Relation<input className={field} value={draft.relation} onChange={(e) => setDraft({ ...draft, relation: e.target.value })} /></label>
          <Button tone="primary" type="submit">Add contact</Button>
        </form>
      </Card>

      <Card>
        <h3 className="text-lg font-bold">Your details (for the 1930 report)</h3>
        <form className="mt-2 grid gap-2" onSubmit={async (e) => {
          e.preventDefault();
          setProfile(await api.saveProfile(profile));
          setMessage("Details saved.");
        }}>
          <label>Name<input className={field} value={profile.name} onChange={(e) => setProfile({ ...profile, name: e.target.value })} /></label>
          <label>Phone<input className={field} value={profile.phone} onChange={(e) => setProfile({ ...profile, phone: e.target.value })} /></label>
          <label>City<input className={field} value={profile.city} onChange={(e) => setProfile({ ...profile, city: e.target.value })} /></label>
          <Button type="submit">Save details</Button>
        </form>
      </Card>
    </div>
  );
}
