import { useCallback, useEffect, useReducer, useRef } from "react";
import { WS_BASE } from "./api";
import { FramePlayer } from "./audio";
import { initialState, reducer } from "./callState";
import type { UiEvent } from "./events";
import { getToken } from "../firebase";

export type Backend = "scripted" | "gemini";

/** Owns the two sockets of a mock call: the UI socket (events and audio) and the mock-call socket (runs the call). */
export function useCall() {
  const [state, dispatch] = useReducer(reducer, initialState);
  const ui = useRef<WebSocket | null>(null);
  const call = useRef<WebSocket | null>(null);
  const player = useRef<FramePlayer | null>(null);

  const teardown = useCallback(() => {
    ui.current?.close();
    call.current?.close();
    player.current?.close();
    ui.current = call.current = player.current = null;
  }, []);

  useEffect(() => teardown, [teardown]);

  const start = useCallback(
    (scenarioId: string, backend: Backend, pace: number) => {
      teardown();
      const sessionId = crypto.randomUUID().replaceAll("-", "");
      dispatch({ type: "connecting", sessionId, scenarioId, backend });
      player.current = new FramePlayer(); // created inside the click so the browser allows audio

      const token = getToken();
      const wsUrl = token ? `${WS_BASE}/ws/ui/${sessionId}?token=${encodeURIComponent(token)}` : `${WS_BASE}/ws/ui/${sessionId}`;

      const socket = new WebSocket(wsUrl);
      socket.binaryType = "arraybuffer";
      socket.onmessage = (message) => {
        if (typeof message.data === "string") dispatch(JSON.parse(message.data) as UiEvent);
        else player.current?.play(message.data as ArrayBuffer);
      };
      socket.onerror = () => dispatch({ type: "error", message: "cannot reach the backend; is it running?" });
      socket.onopen = () => {
        const query = new URLSearchParams({ session_id: sessionId, backend, pace: String(pace) });
        const token = getToken();
        if (token) query.set("token", token);
        call.current = new WebSocket(`${WS_BASE}/ws/mock-call/${scenarioId}?${query}`);
        call.current.onmessage = (m) => {
          const event = JSON.parse(m.data as string) as UiEvent;
          if (event.type === "error") dispatch(event);
        };
      };
      ui.current = socket;
    },
    [teardown],
  );

  const send = useCallback((type: "stop" | "not_a_scam" | "hangup") => {
    ui.current?.send(JSON.stringify({ type }));
  }, []);

  const reset = useCallback(() => {
    teardown();
    dispatch({ type: "reset" });
  }, [teardown]);

  return { state, start, send, reset };
}
