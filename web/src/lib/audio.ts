import { FRAME_CALLER, FRAME_NOTICE, FRAME_USER, FRAME_WHISPER } from "./events";

const RATES: Record<number, number> = {
  [FRAME_CALLER]: 16000,
  [FRAME_NOTICE]: 16000,
  [FRAME_WHISPER]: 24000,
  [FRAME_USER]: 16000,
};

/** Plays PCM frames from the server back to back. Must be created from a click (browser autoplay rules). */
export class FramePlayer {
  private ctx = new AudioContext();
  private nextTime = 0;
  bytes = { caller: 0, whisper: 0 };

  play(frame: ArrayBuffer): void {
    const view = new DataView(frame);
    const tag = view.getUint8(0);
    const rate = RATES[tag];
    if (!rate) return;
    const samples = (frame.byteLength - 1) >> 1;
    if (samples === 0) return;
    const buffer = this.ctx.createBuffer(1, samples, rate);
    const channel = buffer.getChannelData(0);
    for (let i = 0; i < samples; i++) channel[i] = view.getInt16(1 + i * 2, true) / 32768;
    const source = this.ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(this.ctx.destination);
    this.nextTime = Math.max(this.nextTime, this.ctx.currentTime + 0.05);
    source.start(this.nextTime);
    this.nextTime += buffer.duration;
    if (tag === FRAME_WHISPER) this.bytes.whisper += frame.byteLength - 1;
    else this.bytes.caller += frame.byteLength - 1;
  }

  close(): void {
    void this.ctx.close();
  }
}
