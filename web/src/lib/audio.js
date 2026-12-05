import { FRAME_CALLER, FRAME_NOTICE, FRAME_USER, FRAME_WHISPER } from "./events";
const RATES = {
    [FRAME_CALLER]: 16000,
    [FRAME_NOTICE]: 16000,
    [FRAME_WHISPER]: 24000,
    [FRAME_USER]: 16000,
};
// Voice between the two people must stay close to real time. When the network delivers a burst and playback
// falls further behind than this, the late frame is dropped (a brief gap) instead of delaying everything after
// it. The warning and the notice are never dropped.
const LIVE_VOICE = new Set([FRAME_CALLER, FRAME_USER]);
const MAX_BEHIND_SECONDS = 0.4;
/** Plays PCM frames from the server back to back. Must be created from a click (browser autoplay rules). */
export class FramePlayer {
    ctx = new AudioContext({ latencyHint: "interactive" });
    nextTime = 0;
    bytes = { caller: 0, whisper: 0 };
    dropped = 0;
    speakingUntil = 0; // when the last scheduled notice or warning finishes
    /** True while a notice or warning is playing, plus a short tail for the speaker's echo to die away. */
    isSpeaking() {
        return this.ctx.currentTime < this.speakingUntil + 0.4;
    }
    /** Resolves once the browser lets this player make sound. */
    async resume() {
        await this.ctx.resume();
    }
    play(frame) {
        const view = new DataView(frame);
        const tag = view.getUint8(0);
        const rate = RATES[tag];
        if (!rate)
            return;
        const samples = (frame.byteLength - 1) >> 1;
        if (samples === 0)
            return;
        if (LIVE_VOICE.has(tag) && this.nextTime - this.ctx.currentTime > MAX_BEHIND_SECONDS) {
            this.dropped++;
            return;
        }
        const buffer = this.ctx.createBuffer(1, samples, rate);
        const channel = buffer.getChannelData(0);
        for (let i = 0; i < samples; i++)
            channel[i] = view.getInt16(1 + i * 2, true) / 32768;
        const source = this.ctx.createBufferSource();
        source.buffer = buffer;
        source.connect(this.ctx.destination);
        this.nextTime = Math.max(this.nextTime, this.ctx.currentTime + 0.05);
        source.start(this.nextTime);
        this.nextTime += buffer.duration;
        if (tag === FRAME_WHISPER || tag === FRAME_NOTICE)
            this.speakingUntil = this.nextTime;
        if (tag === FRAME_WHISPER)
            this.bytes.whisper += frame.byteLength - 1;
        else
            this.bytes.caller += frame.byteLength - 1;
    }
    close() {
        void this.ctx.close();
    }
}
