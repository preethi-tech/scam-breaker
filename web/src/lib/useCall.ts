import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { WS_BASE } from "./api";
import { FramePlayer } from "./audio";
import { initialState, reducer, type TestMode } from "./callState";
import type { UiEvent } from "./events";
import { RecordingStreamer, type Recording } from "./file";
import { MicStreamer } from "./mic";
import { loadSettings, screen } from "./protection";
import { getToken } from "../firebase";

export type Backend = "scripted" | "gemini";
export type LiveLanguage = "en" | "hi" | "ta";
export const WS_UNAUTHORIZED = 4401; // close code the backend uses when the sign-in token is missing or invalid
const SETTLE_AFTER_RECORDING_MS = 6000; // Gemini reports the last cues a few seconds after the audio ends

/** Adds the sign-in token: browsers cannot set headers on a WebSocket, so it goes in the query. */
export function wsUrl(path: string, params: Record<string, string> = {}): string {
  const token = getToken();
  const query = new URLSearchParams({ ...params, ...(token ? { token } : {}) }).toString();
  return `${WS_BASE}${path}${query ? `?${query}` : ""}`;
}

/** Mean loudness of a PCM chunk, 0 to 1, for the "listening" meter. */
function loudness(pcm: ArrayBuffer): number {
  const samples = new Int16Array(pcm);
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += Math.abs(samples[i]);
  return samples.length ? Math.min(1, (sum / samples.length / 32768) * 8) : 0;
}

/**
 * Owns the protected user's side of every test:
 * - recording: a scripted call streamed by the server (mock-call socket), or an upload this phone streams
 * - call: a live two-device call; this phone's mic goes to the other person
 * - mic: this phone's own mic plays the caller
 */
export function useCall() {
  const [state, dispatchRaw] = useReducer(reducer, initialState);
  const [muted, setMutedState] = useState(false);
  const [level, setLevel] = useState(0);
  const [position, setPosition] = useState(0);
  const ui = useRef<WebSocket | null>(null);
  const call = useRef<WebSocket | null>(null);
  const player = useRef<FramePlayer | null>(null);
  const mic = useRef<MicStreamer | null>(null);
  const recording = useRef<RecordingStreamer | null>(null);
  const timers = useRef<number[]>([]);
  const mutedRef = useRef(false);
  const warningTimed = useRef(false); // the first warning audio's arrival has been reported for this call

  const teardown = useCallback(() => {
    ui.current?.close();
    call.current?.close();
    player.current?.close();
    mic.current?.stop();
    recording.current?.stop();
    timers.current.forEach((t) => window.clearInterval(t));
    ui.current = call.current = player.current = mic.current = recording.current = null;
    timers.current = [];
    mutedRef.current = false;
    setMutedState(false);
    setLevel(0);
    setPosition(0);
  }, []);

  useEffect(() => teardown, [teardown]);

  const onEvent = useCallback((event: UiEvent) => {
    if (event.type === "incoming") {
      // Decided here, from contacts kept on this phone; the server learns only protect or not.
      const { mode, contacts } = loadSettings();
      const screening = screen(event.number, mode, contacts, Date.now());
      dispatchRaw({ type: "screened", screening });
      ui.current?.send(JSON.stringify({ type: "protect", on: screening.protect }));
    }
    if (event.type === "risk" && event.cooldown && event.score === 0) player.current?.stopWarning(); // stopped
    dispatchRaw({ ...event, at: Date.now() });
    if (event.type === "warning" || event.type === "check_first") navigator.vibrate?.(200);
    if (event.type === "intervention") {
      navigator.vibrate?.([300, 120, 300]);
      recording.current?.setHeld(true); // the recording plays the caller: on hold, like a real call
    }
    if (event.type === "risk" && event.cooldown && event.score === 0) recording.current?.setHeld(false);
  }, []);

  const openUi = useCallback(
    (mode: TestMode, scenarioId: string, backend: string, params: Record<string, string>) => {
      teardown();
      const sessionId = crypto.randomUUID().replaceAll("-", "");
      dispatchRaw({ type: "connecting", mode, sessionId, scenarioId, backend });
      player.current = new FramePlayer(); // created inside the click so the browser allows audio
      warningTimed.current = false;
      const socket = new WebSocket(wsUrl(`/ws/ui/${sessionId}`, params));
      socket.binaryType = "arraybuffer";
      socket.onmessage = (message) => {
        if (typeof message.data === "string") {
          onEvent(JSON.parse(message.data) as UiEvent);
          return;
        }
        const heardIn = player.current?.play(message.data as ArrayBuffer) ?? null;
        if (heardIn !== null && !warningTimed.current) {
          // Timing only: the server halves the round trip for the network hop; device_ms is this phone's own delay.
          warningTimed.current = true;
          socket.send(JSON.stringify({ type: "warning_received", device_ms: Math.round(heardIn * 1000) }));
        }
      };
      socket.onerror = () => dispatchRaw({ type: "error", message: "cannot reach the backend; is it running?" });
      socket.onclose = (event) => {
        mic.current?.stop();
        recording.current?.stop();
        recording.current = null;
        if (event.code === WS_UNAUTHORIZED) dispatchRaw({ type: "error", message: "the backend rejected the sign-in" });
      };
      ui.current = socket;
      return { socket, sessionId };
    },
    [teardown, onEvent],
  );

  /** Streams this phone's mic on the UI socket. In mic mode it pauses while the phone itself is speaking. */
  const streamMic = useCallback((pauseWhileSpeaking: boolean) => {
    const streamer = new MicStreamer();
    mic.current = streamer;
    streamer
      .start((pcm) => {
        setLevel(mutedRef.current ? 0 : loudness(pcm));
        if (mutedRef.current || ui.current?.readyState !== WebSocket.OPEN) return;
        if (pauseWhileSpeaking && player.current?.isSpeaking()) return; // never let Gemini hear its own warning
        ui.current.send(pcm);
      })
      .then(() => player.current?.resume())
      .catch((error: unknown) => {
        ui.current?.close();
        dispatchRaw({ type: "error", message: `microphone unavailable: ${error instanceof Error ? error.message : String(error)}` });
      });
  }, []);

  const startScenario = useCallback(
    (scenarioId: string, backend: Backend, pace: number) => {
      const { socket, sessionId } = openUi("recording", scenarioId, backend, {});
      socket.onopen = () => {
        call.current = new WebSocket(wsUrl(`/ws/mock-call/${scenarioId}`, { session_id: sessionId, backend, pace: String(pace) }));
        call.current.onmessage = (m) => {
          const event = JSON.parse(m.data as string) as UiEvent;
          if (event.type === "error") dispatchRaw(event);
        };
      };
    },
    [openUi],
  );

  const startRecording = useCallback(
    (file: Recording, language: LiveLanguage, backend: Backend) => {
      const { socket } = openUi("recording", file.name, backend, { solo: "file", language, backend });
      const streamer = new RecordingStreamer(file); // created inside the click
      recording.current = streamer;
      socket.addEventListener("open", () => {
        const send = (pcm: ArrayBuffer) => {
          if (socket.readyState === WebSocket.OPEN) socket.send(pcm);
        };
        const hangUp = () => {
          if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "hangup" }));
        };
        void streamer.start(send, () => timers.current.push(window.setTimeout(hangUp, SETTLE_AFTER_RECORDING_MS)));
        timers.current.push(window.setInterval(() => setPosition(recording.current?.position() ?? 0), 250));
      });
    },
    [openUi],
  );

  const startLive = useCallback(
    (language: LiveLanguage, backend: Backend) => {
      openUi("call", "live", backend, { live: "1", language, backend });
      streamMic(false);
    },
    [openUi, streamMic],
  );

  const startMic = useCallback(
    (language: LiveLanguage, backend: Backend) => {
      openUi("mic", "mic", backend, { solo: "mic", language, backend });
      streamMic(true);
    },
    [openUi, streamMic],
  );

  const send = useCallback((type: "stop" | "not_a_scam" | "hangup") => {
    if (type !== "hangup") player.current?.stopWarning(); // at once, on this phone, before the server hears of it
    if (ui.current?.readyState === WebSocket.OPEN) ui.current.send(JSON.stringify({ type }));
  }, []);

  /** "Protect this call": ScamBreaker starts listening to a call it was not protecting. */
  const protect = useCallback(() => {
    dispatchRaw({ type: "protection", state: "starting" });
    if (ui.current?.readyState === WebSocket.OPEN) ui.current.send(JSON.stringify({ type: "protect", on: true }));
  }, []);

  const setMuted = useCallback((value: boolean) => {
    mutedRef.current = value;
    setMutedState(value);
  }, []);

  const reset = useCallback(() => {
    teardown();
    dispatchRaw({ type: "reset" });
  }, [teardown]);

  return { state, muted, level, position, startScenario, startRecording, startLive, startMic, send, protect, setMuted, reset };
}

export type CallControls = ReturnType<typeof useCall>;
