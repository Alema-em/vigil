import { useCallback, useEffect, useMemo, useState } from "react";
import { fetchAlert, resolveAlert } from "./api/client";
import type { AlertDetail, ResolveStatus } from "./api/types";
import { DemoBanner } from "./components/DemoBanner";
import { Detail } from "./components/Detail";
import { Feed, type LevelFilter, type StatusFilter } from "./components/Feed";
import { Header } from "./components/Header";
import { StatsStrip } from "./components/StatsStrip";
import { useAlertStream } from "./hooks/useAlertStream";
import { useFavicon } from "./hooks/useFavicon";
import { useStats } from "./hooks/useStats";
import { useTheme } from "./hooks/useTheme";
import styles from "./App.module.css";

export default function App() {
  const { theme, toggle } = useTheme();
  const stream = useAlertStream();
  const { stats } = useStats();
  useFavicon(stream.status, stats?.alerts_last_minute ?? 0);
  const [levelFilter, setLevelFilter] = useState<LevelFilter>("all");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("open");
  const [manualId, setManualId] = useState<number | "cleared" | null>(null);
  const [autoId, setAutoId] = useState<number | null>(null);
  const [detail, setDetail] = useState<AlertDetail | null>(null);
  const newestOpenId = stream.alerts.find((item) => item.status === "open")?.id ?? null;
  if (autoId === null && newestOpenId !== null) {
    setAutoId(newestOpenId);
  }
  const selectedId = manualId === "cleared" ? null : (manualId ?? autoId ?? newestOpenId);
  const shownDetail = selectedId === null ? null : detail;
  const detailLoading = selectedId !== null && detail?.alert.id !== selectedId;

  const visible = useMemo(() => {
    return stream.alerts.filter((item) => {
      if (levelFilter !== "all" && item.level !== levelFilter) return false;
      if (statusFilter === "open" && item.status !== "open") return false;
      if (statusFilter === "reviewed" && item.status === "open") return false;
      return true;
    });
  }, [stream.alerts, levelFilter, statusFilter]);

  useEffect(() => {
    const open = stats ? stats.open_alerts.high + stats.open_alerts.medium : 0;
    document.title = open > 0 ? `Vigil · ${open}` : "Vigil";
  }, [stats]);

  useEffect(() => {
    if (selectedId === null) {
      return;
    }
    let cancelled = false;
    void fetchAlert(selectedId)
      .then((body) => {
        if (!cancelled) setDetail(body);
      })
      .catch(() => {
        if (!cancelled) setDetail(null);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId]);

  const move = useCallback(
    (delta: number) => {
      if (visible.length === 0) return;
      const index = visible.findIndex((item) => item.id === selectedId);
      const next = index < 0 ? 0 : Math.min(visible.length - 1, Math.max(0, index + delta));
      setManualId(visible[next].id);
    },
    [selectedId, visible],
  );

  const resolve = useCallback(
    async (status: ResolveStatus) => {
      if (selectedId === null) return;
      const updated = await resolveAlert(selectedId, status);
      stream.replaceAlert(updated);
      const body = await fetchAlert(selectedId);
      setDetail(body);
    },
    [selectedId, stream],
  );

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.target instanceof HTMLInputElement || event.target instanceof HTMLTextAreaElement) {
        return;
      }
      if (event.key === "j") move(1);
      if (event.key === "k") move(-1);
      if (event.key === "f") void resolve("true_positive");
      if (event.key === "l") void resolve("false_positive");
      if (event.key === "Escape") {
        setManualId("cleared");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [move, resolve]);

  return (
    <div className={styles.page}>
      <Header
        status={stream.status}
        modelReady={stats?.model_ready ?? null}
        flaggedLastMinute={stats?.alerts_last_minute ?? 0}
        theme={theme}
        onToggleTheme={toggle}
      />
      {import.meta.env.VITE_DEMO === "1" ? <DemoBanner /> : null}
      {stream.status !== "watching" ? (
        <p className={styles.lost}>The live watch is disconnected. Retrying.</p>
      ) : null}
      {stream.lagged ? <p className={styles.lost}>The feed skipped messages and reloaded the list.</p> : null}
      <StatsStrip stats={stats} status={stream.status} />
      <div className={styles.split}>
        <Feed
          alerts={stream.alerts}
          pendingCount={stream.pending.length}
          selectedId={selectedId}
          loading={stream.status !== "watching" && stream.alerts.length === 0}
          error={null}
          levelFilter={levelFilter}
          statusFilter={statusFilter}
          onLevel={setLevelFilter}
          onStatus={setStatusFilter}
          onSelect={setManualId}
          onReleasePending={stream.releasePending}
          onScrollHold={stream.setHoldNew}
        />
        <Detail
          detail={shownDetail}
          loading={detailLoading}
          emptyFeed={visible.length === 0}
          onConfirm={() => void resolve("true_positive")}
          onLegitimate={() => void resolve("false_positive")}
          onSelectAlert={setManualId}
        />
      </div>
    </div>
  );
}
