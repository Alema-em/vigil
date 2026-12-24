import { useEffect, useState } from "react";
import { fetchStats } from "../api/client";
import type { StatsResponse } from "../api/types";

export function useStats(): { stats: StatsResponse | null; error: string | null } {
  const [stats, setStats] = useState<StatsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    let timer = 0;

    const tick = async () => {
      if (document.hidden) {
        return;
      }
      try {
        const next = await fetchStats();
        if (!cancelled) {
          setStats(next);
          setError(null);
        }
      } catch {
        if (!cancelled) {
          setError("stats unavailable");
        }
      }
    };

    const loop = () => {
      void tick();
      timer = window.setTimeout(loop, 2000);
    };

    const onVis = () => {
      if (!document.hidden) {
        void tick();
      }
    };

    loop();
    document.addEventListener("visibilitychange", onVis);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, []);

  return { stats, error };
}
