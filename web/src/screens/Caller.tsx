import { useCallback, useEffect, useRef, useState } from "react";
import { FramePlayer } from "../lib/audio";
import type { CallerEvent } from "../lib/events";
import { MicStreamer } from "../lib/mic";
import { WS_UNAUTHORIZED, wsUrl } from "../lib/useCall";
import { BigButton, Banner } from "../components/Banner";

type Status = "idle" | "joining" | "connected" | "hold" | "ended";

/** The caller's device in a live demo call: a teammate plays the scammer. Sees only hold, resume and end. */
export function Caller({ initialCode }: { initialCode: string }) {
  const [code, setCode] = useState(initialCode);
  const [status, setStatus] = useState<Status>("idle");
  const [error, setError] = useState<string | null>(null);
  const socket = useRef<WebSocket | null>(null);
  const mic = useRef<MicStreamer | null>(null);
  const player = useRef<FramePlayer | null>(null);

  const stop = useCallback(() => {
    socket.current?.close();
    mic.current?.stop();
    player.current?.close();
    socket.current = mic.current = player.current = null;
  }, []);

  useEffect(() => stop, [stop]);

  const join = () => {
    stop();
    setError(null);
    setStatus("joining");
    player.current = new FramePlayer(); // created inside the click so the browser allows audio
    const streamer = new MicStreamer();
    mic.current = streamer;
    const ws = new WebSocket(wsUrl(`/ws/live-caller/${code}`));
    ws.binaryType = "arraybuffer";
    socket.current = ws;
    const micReady = streamer.start((pcm) => {
      if (ws.readyState === WebSocket.OPEN) ws.send(pcm);
    });
    // The "AI protection is on" notice must not play while the phone is still asking for the microphone, so the
    // server holds it until this device has both a working mic and a working speaker.
    const announceReady = async () => {
      await micReady;
      await player.current?.resume();
      const tell = () => ws.send(JSON.stringify({ type: "ready" }));
      if (ws.readyState === WebSocket.OPEN) tell();
      else ws.addEventListener("open", tell, { once: true });
    };
    announceReady().catch((e: unknown) => {
      setError(`microphone unavailable: ${e instanceof Error ? e.message : String(e)}`);
      stop();
      setStatus("idle");
    });
    ws.onmessage = (message) => {
      if (typeof message.data !== "string") {
        player.current?.play(message.data as ArrayBuffer);
        return;
      }
      const event = JSON.parse(message.data) as CallerEvent;
      if (event.type === "error") setError(event.message);
      else setStatus(event.type === "resumed" ? "connected" : event.type);
    };
    ws.onerror = () => setError("cannot reach the backend; is it running?");
    ws.onclose = (event) => {
      if (event.code === WS_UNAUTHORIZED) setError("the backend rejected the sign-in");
      mic.current?.stop();
      setStatus((s) => (s === "joining" ? "idle" : "ended"));
    };
  };

  const hangUp = () => socket.current?.send(JSON.stringify({ type: "hangup" }));
  const inCall = status === "connected" || status === "hold";

  return (
    <div className="space-y-4">
      <section className="space-y-3 rounded-xl border-2 border-slate-300 bg-white p-4">
        <h2 className="text-xl font-bold">Caller (demo)</h2>
        <p className="text-slate-700">
          For the demo, a teammate plays the scam caller on this device. Enter the code shown on the protected
          person's screen. You hear them, and they hear you. You never hear ScamBreaker.
        </p>
        <div className="flex flex-wrap items-center gap-3">
          <input
            className="w-40 rounded-lg border-2 border-slate-400 p-2 text-center font-mono text-3xl tracking-widest"
            inputMode="numeric"
            maxLength={6}
            aria-label="Room code"
            value={code}
            disabled={status !== "idle" && status !== "ended"}
            onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
          />
          <BigButton tone="primary" disabled={code.length !== 6 || inCall || status === "joining"} onClick={join}>
            Join call
          </BigButton>
          <BigButton tone="danger" disabled={!inCall} onClick={hangUp}>
            Hang up
          </BigButton>
        </div>
      </section>

      {error && <Banner tone="red" title="Problem">{error}</Banner>}
      {status === "joining" && <Banner tone="slate" title="Connecting..." />}
      {status === "connected" && <Banner tone="green" title="Connected. Speak now." />}
      {status === "hold" && (
        <Banner tone="slate" title="On hold">
          You hear silence: ScamBreaker is speaking to the protected person, and you cannot hear it. (A real caller would
          only hear the silence; this banner exists for the demo.)
        </Banner>
      )}
      {status === "ended" && <Banner tone="slate" title="Call ended." />}
    </div>
  );
}
