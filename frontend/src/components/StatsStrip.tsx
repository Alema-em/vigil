import type { StatsResponse } from "../api/types";
import { useTween } from "../hooks/useTween";
import { formatPrecision, formatPrecisionNote, reviewedCount } from "../lib/format";
import { Sparkline } from "./Sparkline";
import { WatchGlyph } from "./WatchGlyph";
import styles from "./StatsStrip.module.css";

interface StatsStripProps {
  stats: StatsResponse | null;
  status?: "watching" | "reconnecting" | "offline";
}

function Numeral({ value, digits = 0 }: { value: number; digits?: number }) {
  const shown = useTween(value);
  return <div className={styles.numeral}>{shown.toFixed(digits)}</div>;
}

export function StatsStrip({ stats, status = "watching" }: StatsStripProps) {
  const rate = stats?.transactions_per_second ?? 0;
  const flagged = stats?.alerts_last_minute ?? 0;
  const high = stats?.open_alerts.high ?? 0;
  const medium = stats?.open_alerts.medium ?? 0;
  const precision = stats?.precision ?? null;
  const truePositives = stats?.resolved.true_positive ?? 0;
  const falsePositives = stats?.resolved.false_positive ?? 0;
  const reviewed = reviewedCount(truePositives, falsePositives);
  const precisionReady = stats !== null && reviewed >= 5 && precision !== null;

  return (
    <section className={styles.strip}>
      <div className={styles.col}>
        <div className={styles.label}>Payments per second</div>
        {stats ? <Numeral value={rate} digits={1} /> : <div className={styles.numeral}>—</div>}
        <div className={styles.note}>
          {stats ? <Sparkline series={stats.series} /> : "waiting for the first payments"}
        </div>
      </div>
      <div className={styles.col}>
        <div className={styles.label}>Flagged in the last minute</div>
        <div className={styles.flagged}>
          {stats ? <Numeral value={flagged} /> : <div className={styles.numeral}>—</div>}
          <WatchGlyph status={status} flaggedLastMinute={flagged} size={28} />
        </div>
        <div className={styles.note}>medium and high alerts since the last minute</div>
      </div>
      <div className={styles.col}>
        <div className={styles.label}>Awaiting review</div>
        {stats ? <Numeral value={high + medium} /> : <div className={styles.numeral}>—</div>}
        <div className={styles.note}>
          {high} high, {medium} medium
        </div>
      </div>
      <div className={styles.col}>
        <div className={styles.label}>Reviewed precision</div>
        <div className={styles.numeral}>{precisionReady ? formatPrecision(precision) : "—"}</div>
        <div className={styles.note}>
          {stats === null
            ? "resolve alerts to measure"
            : formatPrecisionNote(truePositives, falsePositives)}
        </div>
      </div>
    </section>
  );
}
