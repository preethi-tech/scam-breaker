import { getToken } from "../firebase";
export const API_BASE = import.meta.env.VITE_API_BASE ?? "http://localhost:8080";
export const WS_BASE = API_BASE.replace(/^http/, "ws");
async function request(path, init) {
    const token = getToken();
    const headers = new Headers(init?.headers);
    headers.set("Content-Type", "application/json");
    if (token)
        headers.set("Authorization", `Bearer ${token}`);
    const response = await fetch(`${API_BASE}${path}`, {
        ...init,
        headers,
    });
    if (!response.ok)
        throw new Error(`${init?.method ?? "GET"} ${path} failed: ${response.status}`);
    return (await response.json());
}
const send = (method, body) => ({ method, body: JSON.stringify(body) });
export const api = {
    health: () => request("/healthz"),
    scenarios: () => request("/api/scenarios"),
    summary: () => request("/api/me/summary"),
    profile: () => request("/api/me/profile"),
    saveProfile: (p) => request("/api/me/profile", send("PUT", p)),
    contacts: () => request("/api/trusted-contacts"),
    addContact: (c) => request("/api/trusted-contacts", send("POST", c)),
    deleteEverything: () => request("/api/me/data", { method: "DELETE" }),
    report: (sessionId) => request(`/api/report/${sessionId}`),
    alert: (id) => request(`/api/alerts/${id}`),
};
