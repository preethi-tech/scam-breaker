import { MIC_RATE } from "./mic";

export const MAX_RECORDING_SECONDS = 300;
const CHUNK_SAMPLES = MIC_RATE / 20; // 50 ms, as the mic sends

export interface Recording {
  name: string;
  seconds: number;
  audio: AudioBuffer; // for playback on this phone
  pcm: Int16Array; // 16 kHz mono, what the guardian hears
}

/** Decodes an audio file on this device. The file never leaves the phone; only its audio is streamed, live. */
export async function decodeRecording(file: File): Promise<Recording> {
  const ctx = new AudioContext();
  let audio: AudioBuffer;
  try {
    audio = await ctx.decodeAudioData(await file.arrayBuffer());
  } finally {
    void ctx.close();
  }
  if (audio.duration > MAX_RECORDING_SECONDS) {
    throw new Error(`the recording is ${Math.round(audio.duration)} s long; the limit is ${MAX_RECORDING_SECONDS} s`);
  }
  const offline = new OfflineAudioContext(1, Math.ceil(audio.duration * MIC_RATE), MIC_RATE);
  const source = offline.createBufferSource();
  source.buffer = audio;
  source.connect(offline.destination);
  source.start();
  const mono = (await offline.startRendering()).getChannelData(0);
  const pcm = new Int16Array(mono.length);
  for (let i = 0; i < mono.length; i++) {
    const s = Math.max(-1, Math.min(1, mono[i]));
    pcm[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return { name: file.name, seconds: audio.duration, audio, pcm };
}

/**
 * Plays a recording on this phone and streams the same audio to the guardian in real time, like a caller.
 * `setHeld(true)` silences local playback while the guardian intervenes (the call is "on hold"); streaming goes on.
 */
export class RecordingStreamer {
  private ctx = new AudioContext({ latencyHint: "interactive" }); // created inside the click
  private gain = this.ctx.createGain();
  private source: AudioBufferSourceNode | null = null;
  private timer: number | null = null;
  private startedAt = 0;

  constructor(private readonly recording: Recording) {
    this.gain.connect(this.ctx.destination);
  }

  /** Seconds played so far. */
  position(): number {
    return Math.min(this.recording.seconds, Math.max(0, this.ctx.currentTime - this.startedAt));
  }

  async start(send: (pcm: ArrayBuffer) => void, onDone: () => void): Promise<void> {
    await this.ctx.resume();
    this.source = this.ctx.createBufferSource();
    this.source.buffer = this.recording.audio;
    this.source.connect(this.gain);
    this.startedAt = this.ctx.currentTime;
    this.source.start();
    let sent = 0;
    const { pcm } = this.recording;
    this.timer = window.setInterval(() => {
      const due = Math.min(pcm.length, Math.floor((this.ctx.currentTime - this.startedAt) * MIC_RATE));
      while (sent + CHUNK_SAMPLES <= due || (due === pcm.length && sent < due)) {
        const end = Math.min(sent + CHUNK_SAMPLES, pcm.length);
        send(pcm.slice(sent, end).buffer);
        sent = end;
      }
      if (sent >= pcm.length) {
        this.stopTimer();
        onDone();
      }
    }, 25);
  }

  setHeld(held: boolean): void {
    this.gain.gain.setTargetAtTime(held ? 0 : 1, this.ctx.currentTime, 0.05);
  }

  stop(): void {
    this.stopTimer();
    try {
      this.source?.stop();
    } catch {
      // already stopped
    }
    void this.ctx.close();
  }

  private stopTimer(): void {
    if (this.timer !== null) window.clearInterval(this.timer);
    this.timer = null;
  }
}
