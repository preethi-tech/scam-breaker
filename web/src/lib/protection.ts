/**
 * Which calls ScamBreaker listens to. Decided on this phone, from contacts that stay on this phone: the server is
 * never sent the contact list, only "protect" or "not" for the call in progress.
 *
 * Default: unknown numbers are protected, saved contacts are not (privacy for the people you know). A contact saved
 * in the last week is still treated as unknown, because scammers often ask you to save their number.
 */
export type ProtectMode = "unknown" | "all";

export interface SavedContact {
  id: string;
  name: string;
  number: string;
  savedAt: number; // ms since the epoch
}

export type ScreenReason = "all_calls" | "unknown_number" | "no_caller_id" | "recently_saved" | "saved_contact";

export interface Screening {
  number: string | null;
  name: string | null; // the saved contact's name, if the number is saved
  protect: boolean;
  reason: ScreenReason;
}

export const RECENT_MS = 7 * 24 * 60 * 60 * 1000;
const MIN_DIGITS = 6;

/** Same number however it was written: +91 98765 43210, 098765-43210 and 9876543210 all match. */
export function sameNumber(a: string, b: string): boolean {
  const x = a.replace(/\D/g, "");
  const y = b.replace(/\D/g, "");
  return x.length >= MIN_DIGITS && y.length >= MIN_DIGITS && x.slice(-10) === y.slice(-10);
}

export function screen(number: string | null, mode: ProtectMode, contacts: SavedContact[], now: number): Screening {
  const contact = number ? contacts.find((c) => sameNumber(c.number, number)) : undefined;
  const name = contact?.name ?? null;
  const result = (protect: boolean, reason: ScreenReason): Screening => ({ number, name, protect, reason });
  if (mode === "all") return result(true, "all_calls");
  if (!number) return result(true, "no_caller_id");
  if (!contact) return result(true, "unknown_number");
  if (now - contact.savedAt < RECENT_MS) return result(true, "recently_saved");
  return result(false, "saved_contact");
}

export const SCREEN_TEXT: Record<ScreenReason, string> = {
  all_calls: "You protect every call.",
  unknown_number: "Unknown number: protected.",
  no_caller_id: "No caller ID: protected.",
  recently_saved: "Saved this week, so still protected: scammers often ask you to save their number.",
  saved_contact: "Saved contact: ScamBreaker is not listening.",
};

export interface ProtectionSettings {
  mode: ProtectMode;
  contacts: SavedContact[];
}

const KEY = "scambreaker.protection";
export const DEFAULT_SETTINGS: ProtectionSettings = { mode: "unknown", contacts: [] };

/** From this phone's storage only. Anything unreadable falls back to the default: unknown numbers protected. */
export function loadSettings(storage: Pick<Storage, "getItem"> = localStorage): ProtectionSettings {
  try {
    const saved = JSON.parse(storage.getItem(KEY) ?? "null") as Partial<ProtectionSettings> | null;
    const mode = saved?.mode === "all" ? "all" : "unknown";
    const contacts = Array.isArray(saved?.contacts)
      ? saved.contacts.filter((c) => c && typeof c.number === "string" && typeof c.savedAt === "number")
      : [];
    return { mode, contacts };
  } catch {
    return DEFAULT_SETTINGS;
  }
}

/** Delete Everything also forgets this phone's saved contacts and returns to the default mode. */
export function clearSettings(storage: Pick<Storage, "removeItem"> = localStorage): void {
  storage.removeItem(KEY);
}

export function saveSettings(settings: ProtectionSettings, storage: Pick<Storage, "setItem"> = localStorage): void {
  storage.setItem(KEY, JSON.stringify(settings));
}
