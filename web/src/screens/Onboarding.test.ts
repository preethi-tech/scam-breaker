import { describe, expect, it } from "vitest";
import { hasOnboarded, markOnboarded } from "./Onboarding";

describe("onboarding is shown once", () => {
  it("until it is done, then not again", () => {
    const items = new Map<string, string>();
    const store = { getItem: (k: string) => items.get(k) ?? null, setItem: (k: string, v: string) => void items.set(k, v) };
    expect(hasOnboarded(store)).toBe(false);
    markOnboarded(store);
    expect(hasOnboarded(store)).toBe(true);
  });
});
