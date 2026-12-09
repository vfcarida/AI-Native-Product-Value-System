import { useEffect, useRef, useState } from 'react';
import type { FlagWsMessage } from '../types';

export type WebSocketStatus = 'connecting' | 'connected' | 'disconnected';

interface UseWebSocketOptions {
  enabled?: boolean;
  reconnectDelayMs?: number;
}

export function useWebSocket(
  url: string,
  options: UseWebSocketOptions = {},
): { status: WebSocketStatus; lastMessage: FlagWsMessage | null } {
  const { enabled = true, reconnectDelayMs = 5000 } = options;
  const [status, setStatus] = useState<WebSocketStatus>('disconnected');
  const [lastMessage, setLastMessage] = useState<FlagWsMessage | null>(null);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    if (!enabled || !url) {
      setStatus('disconnected');
      return undefined;
    }

    let cancelled = false;
    let socket: WebSocket | null = null;

    const connect = (): void => {
      if (cancelled) return;
      setStatus('connecting');
      try {
        socket = new WebSocket(url);
      } catch {
        setStatus('disconnected');
        timerRef.current = window.setTimeout(connect, reconnectDelayMs);
        return;
      }

      socket.onopen = () => {
        if (!cancelled) {
          setStatus('connected');
        }
      };

      socket.onmessage = (event: MessageEvent<string>) => {
        if (cancelled) return;
        try {
          const parsed = JSON.parse(event.data) as FlagWsMessage;
          if (parsed.type === 'ping') {
            socket?.send(JSON.stringify({ type: 'pong' }));
            return;
          }
          setLastMessage(parsed);
        } catch {
          // Ignore malformed wire frames.
        }
      };

      socket.onerror = () => {
        socket?.close();
      };

      socket.onclose = (event: CloseEvent) => {
        if (cancelled) return;
        setStatus('disconnected');
        // Stop tight retries if rejected for missing/invalid credentials (WS 4401).
        if (event.code !== 4401) {
          timerRef.current = window.setTimeout(connect, reconnectDelayMs);
        }
      };
    };

    connect();

    return () => {
      cancelled = true;
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
      socket?.close();
    };
  }, [url, enabled, reconnectDelayMs]);

  return { status, lastMessage };
}
