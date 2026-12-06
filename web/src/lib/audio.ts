import { FRAME_CALLER, FRAME_NOTICE, FRAME_NUDGE, FRAME_USER, FRAME_WHISPER } from "./events";

const RATES: Record<number, number> = {
  [FRAME_CALLER]: 16000,
  [FRAME_NOTICE]: 16000,
  [FRAME_WHISPER]: 24000,
  [FRAME_USER]: 16000,
  [FRAME_NUDGE]: 24000,
};
// ScamBreaker's own voice: Stop silences it, and the mic is paused under it in mic mode.
const OWN_VOICE = new Set([FRAME_WHISPER, FRAME_NOTICE, FRAME_NUDGE]);
const STOPPABLE = new Set([FRAME_WHISPER, FRAME_NUDGE]);
// Voice between the two people must stay close to real time. When the network delivers a burst and playback
// falls further behind than this, the late frame is dropped (a brief gap) instead of delaying everything after
// it. The warning and the notice are never dropped.
const LIVE_VOICE = new Set([FRAME_CALLER, FRAME_USER]);
const MAX_BEHIND_SECONDS = 0.4;

/** Plays PCM frames from the server back to back. Must be created from a click (browser autoplay rules). */
export class FramePlayer {
  private nextTime = 0;
  private warning = new Set<AudioBufferSourceNode>(); // warning audio scheduled and not yet finished
  bytes = { caller: 0, whisper: 0 };
  dropped = 0;
  private speakingUntil = 0; // when the last scheduled notice or warning finishes

  constructor(private ctx: AudioContext = new AudioContext({ latencyHint: "interactive" })) {}

  /** True while a notice or warning is playing, plus a short tail for the speaker's echo to die away. */
  isSpeaking(): boolean {
    return this.ctx.currentTime < this.speakingUntil + 0.4;
  }

  /** Resolves once the browser lets this player make sound. */
  async resume(): Promise<void> {
    await this.ctx.resume();
  }

  /** Schedules the frame. For warning audio, returns the seconds until it is heard: the wait in the playback
   * queue plus the audio output's own delay. Otherwise null. */
  play(frame: ArrayBuffer): number | null {
    const view = new DataView(frame);
    const tag = view.getUint8(0);
    const rate = RATES[tag];
    if (!rate) return null;
    const samples = (frame.byteLength - 1) >> 1;
    if (samples === 0) return null;
    if (LIVE_VOICE.has(tag) && this.nextTime - this.ctx.currentTime > MAX_BEHIND_SECONDS) {
      this.dropped++;
      return null;
    }
    const buffer = this.ctx.createBuffer(1, samples, rate);
    const channel = buffer.getChannelData(0);
    for (let i = 0; i < samples; i++) channel[i] = view.getInt16(1 + i * 2, true) / 32768;
    const source = this.ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(this.ctx.destination);
    this.nextTime = Math.max(this.nextTime, this.ctx.currentTime + 0.05);
    const heardIn = this.nextTime - this.ctx.currentTime + this.ctx.baseLatency + (this.ctx.outputLatency || 0);
    source.start(this.nextTime);
    this.nextTime += buffer.duration;
    if (OWN_VOICE.has(tag)) this.speakingUntil = this.nextTime;
    if (STOPPABLE.has(tag)) {
      this.warning.add(source);
      source.onended = () => this.warning.delete(source);
    }
    if (STOPPABLE.has(tag)) this.bytes.whisper += frame.byteLength - 1;
    else this.bytes.caller += frame.byteLength - 1;
    return tag === FRAME_WHISPER ? heardIn : null;
  }

  /** The user stopped the warning: silence it now, including audio already received and queued. Barge-in must
   * not wait for the server: the recorded warning arrives in one piece, up to 13 s long. Returns the number of
   * pieces silenced. */
  stopWarning(): number {
    const stopped = this.warning.size;
    for (const source of this.warning) source.stop();
    this.warning.clear();
    if (stopped > 0) {
      this.nextTime = this.ctx.currentTime;
      this.speakingUntil = this.ctx.currentTime; // the echo tail in isSpeaking still applies
    }
    return stopped;
  }

  close(): void {
    void this.ctx.close();
  }
}
