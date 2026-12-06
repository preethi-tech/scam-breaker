import { describe, expect, it } from "vitest";
import { clearSettings, loadSettings, RECENT_MS, sameNumber, saveSettings, screen, type SavedContact } from "./protection";

const NOW = 1_800_000_000_000;
const rohan: SavedContact = { id: "1", name: "Rohan", number: "+91 98765 43210", savedAt: NOW - 30 * 24 * 3600 * 1000 };
const newOne: SavedContact = { id: "2", name: "SBI officer", number: "9123456780", savedAt: NOW - 2 * 24 * 3600 * 1000 };

describe("which calls are protected", () => {
  it("does not listen to a saved contact by default", () => {
    expect(screen("+919876543210", "unknown", [rohan], NOW)).toEqual(
      { number: "+919876543210", name: "Rohan", protect: false, reason: "saved_contact" },
    );
  });

  it("protects unknown numbers, calls with no caller ID, and numbers saved this week", () => {
    expect(screen("+919999999999", "unknown", [rohan], NOW).reason).toBe("unknown_number");
    expect(screen(null, "unknown", [rohan], NOW).reason).toBe("no_caller_id");
    const recent = screen("+91 91234 56780", "unknown", [rohan, newOne], NOW);
    expect([recent.protect, recent.reason, recent.name]).toEqual([true, "recently_saved", "SBI officer"]);
    const week = screen("9123456780", "unknown", [{ ...newOne, savedAt: NOW - RECENT_MS }], NOW);
    expect(week.protect).toBe(false);
  });

  it("protects everyone, saved contacts included, in all-calls mode", () => {
    expect(screen("+919876543210", "all", [rohan], NOW)).toMatchObject({ protect: true, reason: "all_calls", name: "Rohan" });
  });

  it("matches a number however it was written, but not short fragments", () => {
    expect(sameNumber("+91 98765-43210", "098765 43210")).toBe(true);
    expect(sameNumber("9876543210", "9876543211")).toBe(false);
    expect(sameNumber("123", "+91 123")).toBe(false);
  });
});

describe("settings stay on this phone", () => {
  const memory = () => {
    const items = new Map<string, string>();
    return {
      getItem: (k: string) => items.get(k) ?? null,
      setItem: (k: string, v: string) => void items.set(k, v),
      removeItem: (k: string) => void items.delete(k),
    };
  };

  it("defaults to protecting unknown numbers, also when storage is unreadable", () => {
    expect(loadSettings(memory())).toEqual({ mode: "unknown", contacts: [] });
    const broken = { getItem: () => "{not json" };
    expect(loadSettings(broken)).toEqual({ mode: "unknown", contacts: [] });
  });

  it("round-trips the mode and contacts", () => {
    const store = memory();
    saveSettings({ mode: "all", contacts: [rohan] }, store);
    expect(loadSettings(store)).toEqual({ mode: "all", contacts: [rohan] });
  });

  it("is forgotten by Delete Everything", () => {
    const store = memory();
    saveSettings({ mode: "all", contacts: [rohan] }, store);
    clearSettings(store);
    expect(loadSettings(store)).toEqual({ mode: "unknown", contacts: [] });
  });
});
