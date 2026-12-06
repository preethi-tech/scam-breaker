import { useState } from "react";
import { Button, Card, Icon, Segmented } from "../components/ui";
import { api } from "../lib/api";
import { loadSettings, saveSettings, type ProtectMode } from "../lib/protection";

const SEEN_KEY = "scambreaker.onboarded";
export const hasOnboarded = (storage: Pick<Storage, "getItem"> = localStorage): boolean => storage.getItem(SEEN_KEY) === "1";
export const markOnboarded = (storage: Pick<Storage, "setItem"> = localStorage): void => storage.setItem(SEEN_KEY, "1");

const POINTS = [
  ["It listens to the whole call.", "It judges what is being asked, not keywords, in Hindi, Tamil, English and Hinglish."],
  ["Only you hear the warning.", "The caller is put on hold and hears silence. They are never told."],
  ["It keeps nothing.", "No audio and no words are stored. Only labels such as THREAT, deleted after 7 days."],
];

/** Three steps, once: what it does, which calls to protect, who to tell. Every step can be skipped. */
export function Onboarding({ onDone }: { onDone: () => void }) {
  const [step, setStep] = useState(0);
  const [mode, setMode] = useState<ProtectMode>(() => loadSettings().mode);
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [error, setError] = useState<string | null>(null);
  const field = "mt-1 block min-h-11 w-full rounded-xl border border-white/15 bg-slate-900 p-2 text-white";

  const finish = async (addContact: boolean) => {
    setError(null);
    saveSettings({ ...loadSettings(), mode });
    if (addContact && name.trim() && phone.replace(/\D/g, "").length >= 6) {
      try {
        await api.addContact({ name: name.trim(), phone: phone.trim(), relation: "" });
      } catch {
        setError("Could not save that contact. You can add it later under Privacy & data.");
        return;
      }
    }
    markOnboarded();
    onDone();
  };

  return (
    <div className="space-y-4">
      <p className="text-center text-sm text-slate-400">Step {step + 1} of 3</p>
      {step === 0 && (
        <Card className="space-y-4">
          <p className="flex items-center gap-2 text-2xl font-bold"><Icon name="shield" className="h-7 w-7 text-sky-400" /> How ScamBreaker protects you</p>
          <ul className="space-y-3">
            {POINTS.map(([title, text]) => (
              <li key={title}><p className="font-semibold">{title}</p><p className="text-slate-300">{text}</p></li>
            ))}
          </ul>
          <Button tone="primary" className="w-full" onClick={() => setStep(1)}>Next</Button>
        </Card>
      )}
      {step === 1 && (
        <Card className="space-y-3">
          <p className="text-2xl font-bold">Which calls?</p>
          <Segmented label="Which calls to protect" value={mode}
            options={[{ value: "unknown", label: "Unknown numbers" }, { value: "all", label: "All calls" }]} onChange={setMode} />
          <p className="text-slate-300">
            {mode === "unknown"
              ? "Recommended. Your family and friends' calls are not listened to. A number saved in the last 7 days still counts as unknown, because scammers ask you to save theirs. You can protect any call while it is on."
              : "Every call is listened to, including family and friends."}
          </p>
          <div className="grid grid-cols-2 gap-2">
            <Button onClick={() => setStep(0)}>Back</Button>
            <Button tone="primary" onClick={() => setStep(2)}>Next</Button>
          </div>
        </Card>
      )}
      {step === 2 && (
        <Card className="space-y-3">
          <p className="text-2xl font-bold">Who should we tell?</p>
          <p className="text-slate-300">
            If a call turns into a scam, this person gets a short alert with the warning signs only, and you get a
            one-tap "Call now". You can skip this.
          </p>
          <label className="block">Name<input className={field} value={name} onChange={(e) => setName(e.target.value.slice(0, 40))} /></label>
          <label className="block">Phone
            <input className={field} inputMode="tel" placeholder="+91 98765 43210" value={phone}
              onChange={(e) => setPhone(e.target.value.slice(0, 20))} />
          </label>
          {error && <p role="alert" className="text-amber-300">{error}</p>}
          <div className="grid grid-cols-2 gap-2">
            <Button onClick={() => finish(false)}>Skip</Button>
            <Button tone="primary" disabled={!name.trim() || phone.replace(/\D/g, "").length < 6} onClick={() => finish(true)}>Save and start</Button>
          </div>
        </Card>
      )}
    </div>
  );
}
