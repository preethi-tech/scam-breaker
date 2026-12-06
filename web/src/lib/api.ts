import { getToken } from "../firebase";

export const API_BASE: string = (import.meta.env.VITE_API_BASE as string | undefined) ?? "http://localhost:8080";
export const WS_BASE = API_BASE.replace(/^http/, "ws");

export interface ScenarioInfo {
  id: string;
  label: "genuine" | "scam";
  language: string;
  note: string;
  turns: number;
}
export interface Summary {
  audio_stored: string;
  transcript_stored: string;
  cue_count: number;
  alert_count: number;
  session_count: number;
}
export interface Profile {
  name: string;
  phone: string;
  city: string;
}
export interface Contact {
  id?: string;
  name: string;
  phone: string;
  relation: string;
}
export interface StoredAlert {
  id: string;
  session_id: string;
  summary: string;
  cue_types: string[];
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getToken();
  const headers = new Headers(init?.headers);
  headers.set("Content-Type", "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
  });
  if (!response.ok) throw new Error(`${init?.method ?? "GET"} ${path} failed: ${response.status}`);
  return (await response.json()) as T;
}
const send = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export const api = {
  health: () => request<{ status: string; guardian_backend: string }>("/healthz"),
  scenarios: () => request<ScenarioInfo[]>("/api/scenarios"),
  summary: () => request<Summary>("/api/me/summary"),
  profile: () => request<Profile>("/api/me/profile"),
  saveProfile: (p: Profile) => request<Profile>("/api/me/profile", send("PUT", p)),
  contacts: () => request<Contact[]>("/api/trusted-contacts"),
  addContact: (c: Contact) => request<Contact>("/api/trusted-contacts", send("POST", c)),
  deleteEverything: () => request<Record<string, number>>("/api/me/data", { method: "DELETE" }),
  report: (sessionId: string) => request<{ report: string; family_message: string }>(`/api/report/${sessionId}`),
  alert: (id: string) => request<StoredAlert>(`/api/alerts/${id}`),
};
