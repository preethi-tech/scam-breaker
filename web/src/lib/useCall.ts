import { useCallback, useEffect, useReducer, useRef } from "react";
import { WS_BASE } from "./api";
import { FramePlayer } from "./audio";
import { initialState, reducer, type Action } from "./callState";
import type { UiEvent } from "./events";
import { MicStreamer } from "./mic";
import { getToken } from "../firebase";

export type Backend = "scripted" | "gemini";
export type LiveLanguage = "en" | "hi" | "ta";
export const WS_UNAUTHORIZED = 4401; // close code the backend uses when the sign-in token is missing or invalid

/** Adds the sign-in token: browsers cannot set headers on a WebSocket, so it goes in the query. */
export function wsUrl(path: string, params: Record<string, string> = {}): string {
  const token = getToken();
  const query = new URLSearchParams({ ...params, ...(token ? { token } : {}) }).toString();
  return `${WS_BASE}${path}${query ? `?${query}` : ""}`;
}

/**
 * Owns the protected user's side of a call.
 * Mock call: the UI socket (events and audio) plus the mock-call socket (runs the scenario).
 * Live call: the UI socket alone, which also carries the user's microphone to the caller's device.
 */
export function useCall() {
  const [state, dispatch] = useReducer(reducer, initialState);
  const ui = useRef<WebSocket | null>(null);
  const call = useRef<WebSocket | null>(null);
  const player = useRef<FramePlayer | null>(null);
  const mic = useRef<MicStreamer | null>(null);

  const teardown = useCallback(() => {
    ui.current?.close();
    call.current?.close();
    player.current?.close();
    mic.current?.stop();
    ui.current = call.current = player.current = mic.current = null;
  }, []);

  useEffect(() => teardown, [teardown]);

  const openUi = useCallback(
    (sessionId: string, params: Record<string, string>, action: Action) => {
      teardown();
      dispatch(action);
      player.current = new FramePlayer(); // created inside the click so the browser allows audio
      const socket = new WebSocket(wsUrl(`/ws/ui/${sessionId}`, params));
      socket.binaryType = "arraybuffer";
      socket.onmessage = (message) => {
        if (typeof message.data === "string") dispatch(JSON.parse(message.data) as UiEvent);
        else player.current?.play(message.data as ArrayBuffer);
      };
      socket.onerror = () => dispatch({ type: "error", message: "cannot reach the backend; is it running?" });
      socket.onclose = (event) => {
        mic.current?.stop();
        if (event.code === WS_UNAUTHORIZED) dispatch({ type: "error", message: "the backend rejected the sign-in" });
      };
      ui.current = socket;
      return socket;
    },
    [teardown],
  );

  const start = useCallback(
    (scenarioId: string, backend: Backend, pace: number) => {
      const sessionId = crypto.randomUUID().replaceAll("-", "");
      const socket = openUi(sessionId, {}, { type: "connecting", sessionId, scenarioId, backend });
      socket.onopen = () => {
        const params = { session_id: sessionId, backend, pace: String(pace) };
        call.current = new WebSocket(wsUrl(`/ws/mock-call/${scenarioId}`, params));
        call.current.onmessage = (m) => {
          const event = JSON.parse(m.data as string) as UiEvent;
          if (event.type === "error") dispatch(event);
        };
      };
    },
    [openUi],
  );

  const startLive = useCallback(
    (language: LiveLanguage) => {
      const sessionId = crypto.randomUUID().replaceAll("-", "");
      const streamer = new MicStreamer();
      const micReady = streamer.start((pcm) => {
        if (ui.current?.readyState === WebSocket.OPEN) ui.current.send(pcm);
      });
      const socket = openUi(sessionId, { live: "1", language, backend: "gemini" }, {
        type: "connecting",
        sessionId,
        scenarioId: "live",
        backend: "gemini",
      });
      mic.current = streamer;
      micReady.then(() => player.current?.resume()).catch((error: unknown) => {
        socket.close();
        dispatch({ type: "error", message: `microphone unavailable: ${error instanceof Error ? error.message : String(error)}` });
      });
    },
    [openUi],
  );

  const send = useCallback((type: "stop" | "not_a_scam" | "hangup") => {
    ui.current?.send(JSON.stringify({ type }));
  }, []);

  const reset = useCallback(() => {
    teardown();
    dispatch({ type: "reset" });
  }, [teardown]);

  return { state, start, startLive, send, reset };
}
