import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

let token: string | null = null;
vi.mock("../firebase", () => ({ getToken: () => token }));

import { API_BASE, WS_BASE, api } from "./api";

const reply = (body: unknown, status = 200): Response =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

let fetchMock: ReturnType<typeof vi.fn>;
const lastCall = () => {
  const [url, init] = fetchMock.mock.calls.at(-1) as [string, RequestInit];
  return { url, init, headers: new Headers(init.headers) };
};

beforeEach(() => {
  token = null;
  fetchMock = vi.fn(async () => reply({ ok: true }));
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => vi.unstubAllGlobals());

describe("talking to the backend", () => {
  it("asks the configured backend, as JSON, with no sign-in header before sign-in", async () => {
    await api.health();
    const { url, headers } = lastCall();
    expect(url).toBe(`${API_BASE}/healthz`);
    expect(headers.get("Content-Type")).toBe("application/json");
    expect(headers.has("Authorization")).toBe(false);
  });

  it("sends the sign-in token as a bearer header once there is one", async () => {
    token = "abc.def.ghi";
    await api.summary();
    expect(lastCall().headers.get("Authorization")).toBe("Bearer abc.def.ghi");
  });

  it("returns the parsed body", async () => {
    fetchMock.mockResolvedValueOnce(reply({ name: "A. Kumar", phone: "", city: "Chennai" }));
    expect(await api.profile()).toEqual({ name: "A. Kumar", phone: "", city: "Chennai" });
  });

  it("names the request and the status when the backend refuses", async () => {
    fetchMock.mockResolvedValueOnce(reply({}, 401));
    await expect(api.summary()).rejects.toThrow("GET /api/me/summary failed: 401");
    fetchMock.mockResolvedValueOnce(reply({}, 500));
    await expect(api.saveProfile({ name: "x", phone: "", city: "" })).rejects.toThrow("PUT /api/me/profile failed: 500");
  });

  it("does not hide a network failure", async () => {
    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(api.scenarios()).rejects.toThrow("Failed to fetch");
  });
});

describe("each call goes to the right place", () => {
  it.each([
    ["scenarios", () => api.scenarios(), "GET", "/api/scenarios"],
    ["contacts", () => api.contacts(), "GET", "/api/trusted-contacts"],
    ["report", () => api.report("s1"), "GET", "/api/report/s1"],
    ["alert", () => api.alert("a1"), "GET", "/api/alerts/a1"],
    ["delete everything", () => api.deleteEverything(), "DELETE", "/api/me/data"],
  ])("%s", async (_name, call, method, path) => {
    await call();
    const { url, init } = lastCall();
    expect(url).toBe(`${API_BASE}${path}`);
    expect(init.method ?? "GET").toBe(method);
    expect(init.body).toBeUndefined();
  });

  it("sends the profile as JSON in a PUT", async () => {
    await api.saveProfile({ name: "A. Kumar", phone: "+91-98000-00000", city: "Chennai" });
    const { url, init } = lastCall();
    expect(url).toBe(`${API_BASE}/api/me/profile`);
    expect(init.method).toBe("PUT");
    expect(JSON.parse(init.body as string)).toEqual({ name: "A. Kumar", phone: "+91-98000-00000", city: "Chennai" });
  });

  it("sends a new trusted contact as JSON in a POST", async () => {
    await api.addContact({ name: "Priya", phone: "+91-90000-00000", relation: "daughter" });
    const { init } = lastCall();
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ name: "Priya", phone: "+91-90000-00000", relation: "daughter" });
  });
});

describe("the socket address", () => {
  it("is the backend address with a socket scheme", () => {
    expect(WS_BASE).toBe(API_BASE.replace(/^http/, "ws"));
    expect(WS_BASE.startsWith("ws")).toBe(true);
    expect(API_BASE.startsWith("https") ? WS_BASE.startsWith("wss://") : WS_BASE.startsWith("ws://")).toBe(true);
  });
});
