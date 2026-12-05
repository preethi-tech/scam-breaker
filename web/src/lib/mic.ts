export const MIC_RATE = 16000;
const CHUNK_SAMPLES = MIC_RATE / 20; // 50 ms: smaller chunks cut the delay before audio leaves the phone

// Runs on the audio thread: float samples in, 16-bit little-endian PCM chunks out.
const WORKLET = `
class PcmCapture extends AudioWorkletProcessor {
  constructor() { super(); this.buf = new Int16Array(${CHUNK_SAMPLES}); this.n = 0; }
  process(inputs) {
    const ch = inputs[0][0];
    if (ch) for (let i = 0; i < ch.length; i++) {
      const s = Math.max(-1, Math.min(1, ch[i]));
      this.buf[this.n++] = s < 0 ? s * 0x8000 : s * 0x7fff;
      if (this.n === this.buf.length) {
        this.port.postMessage(this.buf.buffer, [this.buf.buffer]);
        this.buf = new Int16Array(${CHUNK_SAMPLES});
        this.n = 0;
      }
    }
    return true;
  }
}
registerProcessor("pcm-capture", PcmCapture);
`;

/**
 * Streams the microphone as 16 kHz PCM. Nothing is recorded: chunks go straight to the callback.
 * The browser resamples the mic to 16 kHz (Chrome and Edge; Firefox refuses mixed sample rates).
 * Must be started from a click, and needs HTTPS or localhost.
 */
export class MicStreamer {
  private ctx: AudioContext | null = null;
  private stream: MediaStream | null = null;

  async start(onChunk: (pcm: ArrayBuffer) => void): Promise<void> {
    this.ctx = new AudioContext({ sampleRate: MIC_RATE }); // created before any await, while the click still counts
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    const url = URL.createObjectURL(new Blob([WORKLET], { type: "application/javascript" }));
    try {
      await this.ctx.audioWorklet.addModule(url);
    } finally {
      URL.revokeObjectURL(url);
    }
    const capture = new AudioWorkletNode(this.ctx, "pcm-capture");
    capture.port.onmessage = (event: MessageEvent<ArrayBuffer>) => onChunk(event.data);
    const silent = this.ctx.createGain();
    silent.gain.value = 0; // keeps the graph pulled without playing the mic back
    this.ctx.createMediaStreamSource(this.stream).connect(capture).connect(silent).connect(this.ctx.destination);
    await this.ctx.resume();
  }

  stop(): void {
    this.stream?.getTracks().forEach((track) => track.stop());
    void this.ctx?.close();
    this.stream = null;
    this.ctx = null;
  }
}
