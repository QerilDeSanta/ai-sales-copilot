import { useCallback, useEffect, useRef, useState } from "react";
import { useCopilotStore } from "../store/copilotStore";
import type { CopilotEvent } from "@copilot/contracts";

export { startCall } from "../lib/api";

const RECONNECT_BASE_MS = 1000;
const RECONNECT_MAX_MS = 10000;

type WsStatus = "idle" | "connecting" | "connected" | "error";

/**
 * WebSocket transport feeding the Zustand store.
 * Rendering is fully detached: events only mutate store slices.
 * Includes automatic reconnection with exponential backoff.
 */
export function useCopilotWebSocket() {
  const applyEvent = useCopilotStore((s) => s.applyEvent);
  const setConnected = useCopilotStore((s) => s.setConnected);
  const wsRef = useRef<WebSocket | null>(null);
  const urlRef = useRef<string>("");
  const reconnectTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const reconnectAttempt = useRef(0);
  const intentionalClose = useRef(false);
  const [status, setStatus] = useState<WsStatus>("idle");

  const clearReconnect = useCallback(() => {
    if (reconnectTimer.current !== null) {
      clearTimeout(reconnectTimer.current);
      reconnectTimer.current = null;
    }
  }, []);

  const scheduleReconnect = useCallback(() => {
    if (intentionalClose.current) return;
    const delay = Math.min(
      RECONNECT_BASE_MS * Math.pow(2, reconnectAttempt.current),
      RECONNECT_MAX_MS,
    );
    reconnectAttempt.current += 1;
    reconnectTimer.current = setTimeout(() => {
      if (urlRef.current) openSocket(urlRef.current);
    }, delay);
  }, []);

  const openSocket = useCallback((url: string) => {
    wsRef.current?.close();
    setStatus("connecting");
    const ws = new WebSocket(url);
    wsRef.current = ws;
    ws.onopen = () => {
      setStatus("connected");
      setConnected(true);
      reconnectAttempt.current = 0;
    };
    ws.onclose = () => {
      setConnected(false);
      if (!intentionalClose.current) {
        setStatus("connecting");
        scheduleReconnect();
      } else {
        setStatus("idle");
      }
    };
    ws.onerror = () => setStatus("error");
    ws.onmessage = (msg) => {
      try {
        applyEvent(JSON.parse(msg.data) as CopilotEvent);
      } catch {
        /* malformed event -- ignore */
      }
    };
  }, [applyEvent, setConnected, scheduleReconnect]);

  const connect = useCallback((url: string) => {
    intentionalClose.current = false;
    reconnectAttempt.current = 0;
    clearReconnect();
    urlRef.current = url;
    openSocket(url);
  }, [clearReconnect, openSocket]);

  const disconnect = useCallback(() => {
    intentionalClose.current = true;
    clearReconnect();
    wsRef.current?.close();
    wsRef.current = null;
    urlRef.current = "";
    setStatus("idle");
    setConnected(false);
  }, [clearReconnect, setConnected]);

  useEffect(() => () => {
    intentionalClose.current = true;
    clearReconnect();
    wsRef.current?.close();
  }, [clearReconnect]);

  return { connect, disconnect, status };
}
