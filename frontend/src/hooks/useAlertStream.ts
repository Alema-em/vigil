import { useCallback, useEffect, useRef, useState } from "react";
import { alertsSocketUrl, fetchAlerts } from "../api/client";
import type { AlertItem, SocketMessage, StreamStatus } from "../api/types";
import { loadReplayPlayer } from "../demo/replay";
import { backoffMs } from "../lib/backoff";
import { mergeAlerts } from "../lib/merge";

const DEMO = import.meta.env.VITE_DEMO === "1";

function isAlertMessage(value: unknown): value is SocketMessage {
  if (typeof value !== "object" || value === null || !("type" in value)) {
    return false;
  }
  const type = (value as { type: unknown }).type;
  return type === "alert" || type === "ping" || type === "lagged";
}

export function useAlertStream(): {
  alerts: AlertItem[];
  pending: AlertItem[];
  status: StreamStatus;
  lagged: boolean;
  holdNew: boolean;
  setHoldNew: (hold: boolean) => void;
  releasePending: () => void;
  replaceAlert: (item: AlertItem) => void;
} {
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [pending, setPending] = useState<AlertItem[]>([]);
  const [status, setStatus] = useState<StreamStatus>("offline");
  const [lagged, setLagged] = useState(false);
  const [holdNew, setHoldNew] = useState(false);
  const holdRef = useRef(false);
  const attemptRef = useRef(0);
  const socketRef = useRef<WebSocket | null>(null);
  const timerRef = useRef<number>(0);
  const stopped = useRef(false);

  const ingest = useCallback((items: AlertItem[]) => {
    if (holdRef.current) {
      setPending((current) => mergeAlerts(current, items));
      return;
    }
    setAlerts((current) => mergeAlerts(current, items));
  }, []);

  const updateHold = useCallback((hold: boolean) => {
    holdRef.current = hold;
    setHoldNew(hold);
  }, []);

  const loadSnapshot = useCallback(async () => {
    const page = await fetchAlerts({ limit: 100 });
    setAlerts((current) => mergeAlerts(current, page.items));
  }, []);

  const releasePending = useCallback(() => {
    setPending((waiting) => {
      setAlerts((current) => mergeAlerts(current, waiting));
      return [];
    });
    holdRef.current = false;
    setHoldNew(false);
  }, []);

  const replaceAlert = useCallback((item: AlertItem) => {
    setAlerts((current) => mergeAlerts(current, [item]));
    setPending((current) => current.map((row) => (row.id === item.id ? item : row)));
  }, []);

  useEffect(() => {
    stopped.current = false;

    if (DEMO) {
      let unsubscribe: (() => void) | undefined;
      let unsubscribeReset: (() => void) | undefined;
      void loadReplayPlayer()
        .then((replay) => {
          if (stopped.current) {
            return;
          }
          setStatus("watching");
          unsubscribe = replay.subscribe((item) => ingest([item]));
          unsubscribeReset = replay.onReset(() => {
            setAlerts([]);
            setPending([]);
          });
          void loadSnapshot().catch(() => undefined);
        })
        .catch(() => {
          if (!stopped.current) {
            setStatus("offline");
          }
        });
      return () => {
        stopped.current = true;
        unsubscribe?.();
        unsubscribeReset?.();
      };
    }

    const connect = () => {
      if (stopped.current) {
        return;
      }
      setStatus(attemptRef.current === 0 ? "offline" : "reconnecting");
      const socket = new WebSocket(alertsSocketUrl());
      socketRef.current = socket;

      socket.onopen = () => {
        attemptRef.current = 0;
        setStatus("watching");
        void loadSnapshot().catch(() => undefined);
      };

      socket.onmessage = (event: MessageEvent<string>) => {
        try {
          const parsed: unknown = JSON.parse(event.data);
          if (!isAlertMessage(parsed)) {
            return;
          }
          if (parsed.type === "lagged") {
            setLagged(true);
            void loadSnapshot().catch(() => undefined);
            return;
          }
          if (parsed.type === "alert") {
            ingest([parsed.data]);
          }
        } catch {
          /* ignore malformed frames */
        }
      };

      socket.onclose = () => {
        if (stopped.current) {
          return;
        }
        setStatus("reconnecting");
        const wait = backoffMs(attemptRef.current);
        attemptRef.current += 1;
        timerRef.current = window.setTimeout(connect, wait);
      };

      socket.onerror = () => {
        socket.close();
      };
    };

    connect();
    return () => {
      stopped.current = true;
      window.clearTimeout(timerRef.current);
      socketRef.current?.close();
    };
  }, [ingest, loadSnapshot]);

  return {
    alerts,
    pending,
    status,
    lagged,
    holdNew,
    setHoldNew: updateHold,
    releasePending,
    replaceAlert,
  };
}
