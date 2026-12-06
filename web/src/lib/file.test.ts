import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MAX_RECORDING_SECONDS, RecordingStreamer, decodeRecording, type Recording } from "./file";
import { MIC_RATE } from "./mic";

class FakeContext {
  static duration = 2;
  static closed = 0;
  currentTime = 0;
  destination = {};
  gain = { gain: { setTargetAtTime: vi.fn() }, connect: vi.fn() };
  sources: { buffer: unknown; connect: ReturnType<typeof vi.fn>; start: ReturnType<typeof vi.fn>; stop: ReturnType<typeof vi.fn> }[] = [];
  constructor(public options?: unknown) {}
  async decodeAudioData(): Promise<{ duration: number }> {
    return { duration: FakeContext.duration };
  }
  async resume(): Promise<void> {}
  createGain() {
    return this.gain;
  }
  createBufferSource() {
    const source = { buffer: null as unknown, connect: vi.fn(), start: vi.fn(), stop: vi.fn() };
    this.sources.push(source);
    return source;
  }
  close() {
    FakeContext.closed += 1;
    return Promise.resolve();
  }
}

let rendered: number[] = [];
class FakeOfflineContext {
  destination = {};
  constructor(public channels: number, public length: number, public rate: number) {}
  createBufferSource() {
    return { buffer: null, connect: vi.fn(), start: vi.fn() };
  }
  async startRendering() {
    return { getChannelData: () => Float32Array.from(rendered) };
  }
}

const file = (name = "call.wav") => ({ name, arrayBuffer: async () => new ArrayBuffer(8) }) as unknown as File;

beforeEach(() => {
  FakeContext.duration = 2;
  FakeContext.closed = 0;
  rendered = [];
  vi.stubGlobal("AudioContext", FakeContext);
  vi.stubGlobal("OfflineAudioContext", FakeOfflineContext);
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("reading a recording on the phone", () => {
  it("turns the sound into 16 kHz 16-bit samples, clamping anything too loud", async () => {
    rendered = [-2, -1, -0.5, 0, 0.5, 1, 2];
    const recording = await decodeRecording(file("scam.m4a"));
    expect(Array.from(recording.pcm)).toEqual([-32768, -32768, -16384, 0, 16383, 32767, 32767]);
    expect(recording.name).toBe("scam.m4a");
    expect(recording.seconds).toBe(2);
  });

  it("refuses a recording over the time limit and says how long it was", async () => {
    FakeContext.duration = MAX_RECORDING_SECONDS + 1;
    await expect(decodeRecording(file())).rejects.toThrow(`the recording is ${MAX_RECORDING_SECONDS + 1} s long; the limit is ${MAX_RECORDING_SECONDS} s`);
  });

  it("accepts a recording of exactly the limit", async () => {
    FakeContext.duration = MAX_RECORDING_SECONDS;
    await expect(decodeRecording(file())).resolves.toMatchObject({ seconds: MAX_RECORDING_SECONDS });
  });

  it("always lets go of the audio device, even when the file cannot be decoded", async () => {
    vi.spyOn(FakeContext.prototype, "decodeAudioData").mockRejectedValueOnce(new Error("bad file"));
    await expect(decodeRecording(file())).rejects.toThrow("bad file");
    expect(FakeContext.closed).toBe(1);
  });
});

describe("playing a recording as the caller", () => {
  const recording = (samples: number, seconds = 2): Recording =>
    ({ name: "r.wav", seconds, audio: {} as AudioBuffer, pcm: Int16Array.from({ length: samples }, (_, i) => i % 1000) });
  const CHUNK = MIC_RATE / 20; // 50 ms

  const start = async (rec: Recording) => {
    vi.useFakeTimers();
    vi.stubGlobal("window", globalThis);
    const streamer = new RecordingStreamer(rec);
    const ctx = (streamer as unknown as { ctx: FakeContext }).ctx;
    const sent: ArrayBuffer[] = [];
    const done = vi.fn();
    await streamer.start((pcm) => sent.push(pcm), done);
    return { streamer, ctx, sent, done };
  };

  it("sends the audio in 50 ms pieces, in real time, and flushes the short last piece", async () => {
    const { ctx, sent, done } = await start(recording(2000)); // 2.5 pieces of 800 samples
    expect(sent).toHaveLength(0);
    ctx.currentTime = 0.1; // 1600 samples are due
    vi.advanceTimersByTime(25);
    expect(sent.map((b) => b.byteLength)).toEqual([CHUNK * 2, CHUNK * 2]);
    expect(done).not.toHaveBeenCalled();
    ctx.currentTime = 5; // everything is due
    vi.advanceTimersByTime(25);
    expect(sent.map((b) => b.byteLength)).toEqual([CHUNK * 2, CHUNK * 2, 800]);
    expect(done).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(500);
    expect(done).toHaveBeenCalledTimes(1);
    expect(new Int16Array(sent[2])[0]).toBe(1600 % 1000);
  });

  it("holds back a piece that is not yet due", async () => {
    const { ctx, sent } = await start(recording(2000));
    ctx.currentTime = 0.04; // 640 samples: less than one piece
    vi.advanceTimersByTime(25);
    expect(sent).toHaveLength(0);
  });

  it("reports how far through it is, never past the end or before the start", async () => {
    const { streamer, ctx } = await start(recording(2000, 2));
    expect(streamer.position()).toBe(0);
    ctx.currentTime = 1.25;
    expect(streamer.position()).toBe(1.25);
    ctx.currentTime = 99;
    expect(streamer.position()).toBe(2);
  });

  it("silences local playback while on hold, and restores it, without stopping the stream", async () => {
    const { streamer, ctx, sent } = await start(recording(2000));
    streamer.setHeld(true);
    streamer.setHeld(false);
    const calls = ctx.gain.gain.setTargetAtTime.mock.calls.map((c) => c[0]);
    expect(calls).toEqual([0, 1]);
    ctx.currentTime = 0.1;
    vi.advanceTimersByTime(25);
    expect(sent.length).toBeGreaterThan(0);
  });

  it("stops the timer, the sound and the audio device, and can be stopped twice", async () => {
    const { streamer, ctx, sent } = await start(recording(2000));
    streamer.stop();
    expect(ctx.sources[0].stop).toHaveBeenCalled();
    expect(FakeContext.closed).toBe(1);
    ctx.currentTime = 5;
    vi.advanceTimersByTime(100);
    expect(sent).toHaveLength(0);
    ctx.sources[0].stop.mockImplementation(() => {
      throw new Error("already stopped");
    });
    expect(() => streamer.stop()).not.toThrow();
  });
});
