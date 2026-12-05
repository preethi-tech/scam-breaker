import { useCallback, useEffect, useState } from "react";
import { api, type Contact, type Profile, type Summary } from "../lib/api";
import { BigButton, Banner } from "../components/Banner";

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

  const field = "mt-1 block w-full rounded-lg border-2 border-slate-400 p-2";
  return (
    <div className="space-y-4">
      {message && <Banner tone="slate" title={message} />}
      <section className="rounded-xl border-2 border-slate-300 bg-white p-4">
        <h2 className="text-xl font-bold">What is stored</h2>
        {summary && (
          <dl className="mt-2 grid grid-cols-2 gap-2 text-lg">
            <dt>Audio stored</dt><dd className="font-bold">{summary.audio_stored === "none" ? "None" : summary.audio_stored}</dd>
            <dt>Transcript stored</dt><dd className="font-bold">{summary.transcript_stored === "none" ? "None" : summary.transcript_stored}</dd>
            <dt>Warning signs logged</dt><dd className="font-bold">{summary.cue_count}</dd>
            <dt>Alerts</dt><dd className="font-bold">{summary.alert_count}</dd>
            <dt>Calls</dt><dd className="font-bold">{summary.session_count}</dd>
          </dl>
        )}
        {!confirming ? (
          <BigButton tone="danger" className="mt-3" onClick={() => setConfirming(true)}>Delete everything</BigButton>
        ) : (
          <div className="mt-3 space-y-2">
            <p className="text-lg font-semibold">Delete all logged warning signs, alerts and calls now?</p>
            <div className="flex gap-3">
              <BigButton tone="danger" onClick={async () => {
                const counts = await api.deleteEverything();
                setConfirming(false);
                setMessage(`Deleted ${counts.cue_logs} warning signs, ${counts.alerts} alerts, ${counts.sessions} calls.`);
                onDeleted();
                await load();
              }}>Yes, delete</BigButton>
              <BigButton onClick={() => setConfirming(false)}>Cancel</BigButton>
            </div>
          </div>
        )}
      </section>

      <section className="rounded-xl border-2 border-slate-300 bg-white p-4">
        <h2 className="text-xl font-bold">Who is told</h2>
        <ul className="mt-2 text-lg">
          {contacts.length === 0 && <li className="text-slate-600">No trusted contacts yet.</li>}
          {contacts.map((c) => <li key={c.id}>{c.name} ({c.relation || "contact"}) {c.phone}</li>)}
        </ul>
        <form className="mt-3 grid gap-2 sm:grid-cols-3" onSubmit={async (e) => {
          e.preventDefault();
          await api.addContact(draft);
          setDraft({ name: "", phone: "", relation: "" });
          await load();
        }}>
          <label>Name<input required className={field} value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></label>
          <label>Phone<input required className={field} value={draft.phone} onChange={(e) => setDraft({ ...draft, phone: e.target.value })} /></label>
          <label>Relation<input className={field} value={draft.relation} onChange={(e) => setDraft({ ...draft, relation: e.target.value })} /></label>
          <BigButton tone="primary" type="submit" className="sm:col-span-3">Add contact</BigButton>
        </form>
      </section>

      <section className="rounded-xl border-2 border-slate-300 bg-white p-4">
        <h2 className="text-xl font-bold">Your details (for the 1930 report)</h2>
        <form className="mt-2 grid gap-2 sm:grid-cols-3" onSubmit={async (e) => {
          e.preventDefault();
          setProfile(await api.saveProfile(profile));
          setMessage("Details saved.");
        }}>
          <label>Name<input className={field} value={profile.name} onChange={(e) => setProfile({ ...profile, name: e.target.value })} /></label>
          <label>Phone<input className={field} value={profile.phone} onChange={(e) => setProfile({ ...profile, phone: e.target.value })} /></label>
          <label>City<input className={field} value={profile.city} onChange={(e) => setProfile({ ...profile, city: e.target.value })} /></label>
          <BigButton type="submit" className="sm:col-span-3">Save details</BigButton>
        </form>
      </section>
    </div>
  );
}
