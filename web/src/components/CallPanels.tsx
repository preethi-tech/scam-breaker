import { useEffect, useState } from "react";
import { api, type Contact } from "../lib/api";
import type { CallState } from "../lib/callState";
import { CUE_INFO, cueLabel, scamKindLabel, type Latency } from "../lib/events";
import { Button, Card, Icon } from "./ui";

const HOLD_TEXT = {
  call: "The call is on hold. Listen to the warning: the caller cannot hear it.",
  recording: "The recording is on hold while the warning plays.",
  mic: "The warning is playing. Your mic is paused so ScamBreaker does not hear itself.",
};

/**
 * The one card that says what is happening now, in plain words. Built from enum values only.
 * onProtect: offered on a call that is not protected (a saved contact), to start listening.
 */
export function AlertCard({ state, onProtect }: { state: CallState; onProtect?: () => void }) {
  const advice = state.latestCue ? CUE_INFO[state.latestCue]?.advice : null;
  const kind = scamKindLabel(state.scamKind);
  if (state.intervening) {
    return (
      <Card tone="red">
        <div className="flex gap-3">
          <Icon name="alert" className="mt-1 h-8 w-8 shrink-0 text-red-400" />
          <div>
            <p className="text-2xl font-bold text-red-300">This looks like a {kind}</p>
            <p className="mt-1 text-lg font-semibold">You are safe. Hang up now.</p>
            <p className="mt-1 text-slate-300">{HOLD_TEXT[state.mode ?? "call"]}</p>
          </div>
        </div>
      </Card>
    );
  }
  if (state.checking) {
    return (
      <Card tone="amber">
        <div className="flex gap-3">
          <Icon name="alert" className="mt-1 h-8 w-8 shrink-0 text-amber-300" />
          <div>
            <p className="text-2xl font-bold text-amber-200">Check who is calling</p>
            <p className="mt-1 text-lg">
              Someone you know, on a new number, asking for money? Before you pay, call them back on the number you
              have saved, or video call them.
            </p>
            <p className="mt-1 text-slate-300">A real friend or relative will not mind. Never share an OTP.</p>
          </div>
        </div>
      </Card>
    );
  }
  if (state.warning) {
    return (
      <Card tone="amber">
        <div className="flex gap-3">
          <Icon name="alert" className="mt-1 h-8 w-8 shrink-0 text-amber-300" />
          <div>
            <p className="text-2xl font-bold text-amber-200">Possible {kind}</p>
            {advice && <p className="mt-1 text-lg">{advice}</p>}
            <p className="mt-1 text-slate-300">Do not share codes or move money.</p>
          </div>
        </div>
      </Card>
    );
  }
  if (state.protection === "not_protected" && state.phase === "running") {
    return (
      <Card>
        <p className="text-xl font-bold">Not listening</p>
        <p className="mt-1 text-lg">
          {state.caller?.name ?? "This caller"} is a saved contact, so ScamBreaker is not analysing this call.
        </p>
        <p className="mt-1 text-slate-300">If anything feels wrong, such as a new number, money or secrecy, turn it on.</p>
        {onProtect && <Button tone="primary" className="mt-3 w-full" onClick={onProtect}>Protect this call</Button>}
      </Card>
    );
  }
  if (state.protection === "starting" && state.phase === "running") {
    return <Card><p className="text-lg">Starting protection…</p></Card>;
  }
  if (state.protection !== "active" && state.phase === "running") {
    const off = state.protection === "off";
    return (
      <Card tone="amber">
        <div className="flex gap-3">
          <Icon name="alert" className="mt-1 h-8 w-8 shrink-0 text-amber-300" />
          <div>
            <p className="text-2xl font-bold text-amber-200">{off ? "Protection is off for this call" : "Protection paused"}</p>
            <p className="mt-1 text-lg">
              {off ? "ScamBreaker lost its connection and cannot hear this call." : "ScamBreaker is reconnecting."}
            </p>
            <p className="mt-1 text-slate-300">Until it is back, do not share codes or move money.</p>
          </div>
        </div>
      </Card>
    );
  }
  if (state.cooldown) {
    return <Card><p className="text-lg">Stopped. Warnings are paused for 3 minutes.</p></Card>;
  }
  return (
    <Card tone="green">
      <p className="flex items-center gap-2 text-lg"><Icon name="check" className="h-6 w-6 text-emerald-300" />
        Listening quietly. No warning signs so far.</p>
    </Card>
  );
}

/** "What ScamBreaker noticed": one card per kind of sign. Never the words that were said. */
export function CueCards({ cues }: { cues: string[] }) {
  if (cues.length === 0) return null;
  return (
    <div>
      <h3 className="mb-2 text-sm font-semibold uppercase tracking-wide text-slate-400">What ScamBreaker noticed</h3>
      <ul className="space-y-2">
        {cues.map((cue) => (
          <li key={cue} className="rounded-2xl border border-red-500/30 bg-red-500/10 px-4 py-3">
            <p className="font-semibold text-red-200">{cueLabel(cue)}</p>
            <p className="text-sm text-slate-300">{CUE_INFO[cue]?.advice}</p>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-xs text-slate-500">Signs only. No audio and no words from the call are kept or shown.</p>
    </div>
  );
}

const OUTCOMES: Record<string, string> = {
  clear: "No scam signs. ScamBreaker stayed silent.",
  warned: "Warning signs were shown. The call never reached the level for a spoken warning.",
  intervened: "ScamBreaker stepped in and warned you aloud.",
  user_stopped: "You marked it as not a scam.",
  not_protected: "A saved contact: ScamBreaker did not listen to this call.",
  checked: "ScamBreaker asked you to check who was calling before paying.",
};

const TIMING: [keyof Latency, string][] = [
  ["first_cue_ms", "Caller starts speaking → first sign"],
  ["speak_ms", "Caller starts speaking → decision to warn"],
  ["sentence_to_assessment_ms", "Sentence ends → Gemini's judgement"],
  ["assessment_to_decision_ms", "→ rules decide"],
  ["decision_to_send_ms", "→ warning leaves the server"],
  ["network_ms", "→ reaches this phone"],
  ["device_ms", "→ phone plays it"],
  ["sentence_to_heard_ms", "Sentence ends → you hear the warning"],
  ["voice_ms", "Decision → Gemini's own voice"],
  ["cue_log_save_ms", "Saving the log (after the warning)"],
];

const duration = (ms: number): string => (ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`);

/** What to do next, by how the call ended. Plain steps from the outcome only: nothing from the call itself. */
const NEXT_STEPS: Record<string, { title: string; steps: string[] }> = {
  intervened: {
    title: "What to do now",
    steps: [
      "Do not call the number back, and do not pay or share any code.",
      "Tell someone you trust, now. Scammers rely on you staying alone.",
      "If you already paid or shared a code or PIN, call your bank to block it, then 1930, within the hour.",
    ],
  },
  checked: {
    title: "Before you pay",
    steps: [
      "Call them back on the number you have saved for them, or video call.",
      "A real friend or relative will be glad you checked.",
      "Never share an OTP or PIN, whoever it is.",
    ],
  },
  warned: {
    title: "Stay careful",
    steps: ["The call raised warning signs. Do not pay or share any code because of this call."],
  },
};

/** "Call family now": the user's trusted contacts, then the helpline. Only after a call that raised concern. */
function NextSteps({ outcome }: { outcome: string | null }) {
  const [contacts, setContacts] = useState<Contact[]>([]);
  const advice = NEXT_STEPS[outcome ?? ""];
  useEffect(() => {
    if (advice) api.contacts().then(setContacts, () => setContacts([]));
  }, [advice]);
  if (!advice) return null;
  const serious = outcome === "intervened";
  return (
    <div className="mt-4 rounded-2xl border border-white/10 bg-black/20 p-3">
      <p className="font-semibold">{advice.title}</p>
      <ol className="mt-1 list-decimal space-y-1 pl-5 text-slate-300">
        {advice.steps.map((step) => <li key={step}>{step}</li>)}
      </ol>
      <div className="mt-3 grid gap-2">
        {contacts.map((c) => (
          <a key={c.id ?? c.phone} href={`tel:${c.phone}`}
            className="min-h-12 rounded-2xl bg-white px-5 py-3 text-center font-semibold text-slate-950">
            Call {c.name} now
          </a>
        ))}
        {contacts.length === 0 && (
          <p className="text-sm text-slate-400">Add someone to tell under Privacy &amp; data in the menu, so next time it is one tap.</p>
        )}
        {serious && (
          <a href="tel:1930" className="min-h-12 rounded-2xl bg-red-600 px-5 py-3 text-center font-semibold text-white">
            Call 1930 (cybercrime helpline)
          </a>
        )}
      </div>
    </div>
  );
}

export function CallSummary({ state, onFamily, onReport, onAgain }:
  { state: CallState; onFamily: () => void; onReport: () => void; onAgain: () => void }) {
  const timing = TIMING.filter(([key]) => state.latency?.[key] !== undefined);
  return (
    <Card>
      <p className="text-sm uppercase tracking-wide text-slate-400">Call summary</p>
      <p className="mt-1 text-lg font-semibold">{OUTCOMES[state.outcome ?? ""] ?? "The call ended."}</p>
      <p className="text-slate-300">Highest risk: {state.maxScore}</p>
      {timing.length > 0 && (
        <dl className="mt-3 grid grid-cols-[1fr_auto] gap-x-3 gap-y-1 text-sm text-slate-300">
          {timing.map(([key, label]) => (
            <div key={key} className="contents">
              <dt>{label}</dt>
              <dd className="text-right font-mono text-white">{duration(state.latency?.[key] ?? 0)}</dd>
            </div>
          ))}
        </dl>
      )}
      <NextSteps outcome={state.outcome} />
      <div className="mt-4 grid grid-cols-2 gap-2">
        <Button onClick={onFamily} disabled={!state.alert}>Family alert</Button>
        <Button onClick={onReport} disabled={!state.sessionId}>1930 report</Button>
        <Button tone="light" className="col-span-2" onClick={onAgain}>New test</Button>
      </div>
    </Card>
  );
}
