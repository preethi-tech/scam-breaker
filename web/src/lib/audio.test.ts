import { describe, expect, it } from "vitest";
import { FramePlayer } from "./audio";
import { FRAME_CALLER, FRAME_NUDGE, FRAME_WHISPER } from "./events";

/** Just enough of an AudioContext to schedule and stop sources. */
class FakeSource {
  buffer: unknown = null;
  onended: (() => void) | null = null;
  startedAt: number | null = null;
  stopped = false;
  connect(): void {}
  start(at: number): void {
    this.startedAt = at;
  }
  stop(): void {
    this.stopped = true;
    this.onended?.();
  }
}

function fakeContext() {
  const sources: FakeSource[] = [];
  const ctx = {
    currentTime: 0,
    baseLatency: 0.01,
    outputLatency: 0.02,
    destination: {},
    createBuffer: (_channels: number, samples: number, rate: number) => ({
      duration: samples / rate,
      getChannelData: () => new Float32Array(samples),
    }),
    createBufferSource: () => {
      const source = new FakeSource();
      sources.push(source);
      return source;
    },
    resume: async () => {},
    close: async () => {},
  };
  return { ctx: ctx as unknown as AudioContext, sources, clock: ctx };
}

function frame(tag: number, seconds: number, rate: number): ArrayBuffer {
  const bytes = new Uint8Array(1 + Math.round(seconds * rate) * 2);
  bytes[0] = tag;
  return bytes.buffer;
}

describe("barge-in on the phone", () => {
  it("silences the whole queued warning at once when the user stops it", () => {
    const { ctx, sources, clock } = fakeContext();
    const player = new FramePlayer(ctx);
    player.play(frame(FRAME_WHISPER, 12, 24000)); // the recorded warning arrives in one piece
    player.play(frame(FRAME_WHISPER, 0.1, 24000)); // then Gemini's follow-up starts
    clock.currentTime = 2;
    expect(player.isSpeaking()).toBe(true);
    expect(player.stopWarning()).toBe(2);
    expect(sources.every((s) => s.stopped)).toBe(true);
    clock.currentTime = 2.5; // past the short echo tail, not ten more seconds of warning
    expect(player.isSpeaking()).toBe(false);
  });

  it("never stops the caller's voice, and does nothing when no warning is playing", () => {
    const { ctx, sources } = fakeContext();
    const player = new FramePlayer(ctx);
    player.play(frame(FRAME_CALLER, 0.1, 16000));
    expect(player.stopWarning()).toBe(0);
    expect(sources[0].stopped).toBe(false);
  });

  it("schedules what comes after a stop right away, not after the silenced warning", () => {
    const { ctx, sources, clock } = fakeContext();
    const player = new FramePlayer(ctx);
    player.play(frame(FRAME_WHISPER, 12, 24000));
    clock.currentTime = 1;
    player.stopWarning();
    player.play(frame(FRAME_CALLER, 0.1, 16000));
    expect(sources[1].startedAt).toBeCloseTo(1.05);
  });

  it("reports how long until the warning is heard, for the latency receipt", () => {
    const { ctx } = fakeContext();
    const player = new FramePlayer(ctx);
    expect(player.play(frame(FRAME_WHISPER, 0.1, 24000))).toBeCloseTo(0.05 + 0.01 + 0.02);
    expect(player.play(frame(FRAME_CALLER, 0.1, 16000))).toBeNull();
  });
});

describe("the call-them-back nudge", () => {
  it("plays at 24 kHz, is not timed as the warning, and Stop silences it too", () => {
    const { ctx, sources } = fakeContext();
    const player = new FramePlayer(ctx);
    expect(player.play(frame(FRAME_NUDGE, 2, 24000))).toBeNull();
    expect(player.isSpeaking()).toBe(true);
    expect(player.stopWarning()).toBe(1);
    expect(sources[0].stopped).toBe(true);
  });
});
