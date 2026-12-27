import type { AlertItem } from "../api/types";
import { useNow } from "../hooks/useNow";
import { formatArrival, riskLabel } from "../lib/format";
import styles from "./Feed.module.css";

export type LevelFilter = "all" | "high" | "medium";
export type StatusFilter = "open" | "reviewed" | "all";

interface FeedProps {
  alerts: AlertItem[];
  pendingCount: number;
  selectedId: number | null;
  loading: boolean;
  error: string | null;
  levelFilter: LevelFilter;
  statusFilter: StatusFilter;
  onLevel: (value: LevelFilter) => void;
  onStatus: (value: StatusFilter) => void;
  onSelect: (id: number) => void;
  onReleasePending: () => void;
  onScrollHold: (hold: boolean) => void;
}

function matches(item: AlertItem, level: LevelFilter, status: StatusFilter): boolean {
  if (level !== "all" && item.level !== level) return false;
  if (status === "open" && item.status !== "open") return false;
  if (status === "reviewed" && item.status === "open") return false;
  return true;
}

export function FeedRow({
  item,
  selected,
  fresh,
  nowMs,
  onSelect,
}: {
  item: AlertItem;
  selected: boolean;
  fresh: boolean;
  nowMs: number;
  onSelect: (id: number) => void;
}) {
  const high = item.level === "high";
  return (
    <button
      type="button"
      data-alert-id={item.id}
      className={`${styles.row} ${selected ? styles.selected : ""} ${fresh ? styles.fresh : ""}`}
      onClick={() => onSelect(item.id)}
    >
      <span className={styles.time}>{formatArrival(item.created_at, nowMs)}</span>
      <span className={styles.level}>
        <span className={`${styles.mark} ${high ? styles.markHigh : styles.markMed}`} />
        {riskLabel(item.level)}
      </span>
      <span className={`${styles.risk} ${high ? styles.riskHigh : styles.riskMed}`}>
        {item.risk}
        <span className={styles.meter} aria-hidden="true">
          <span className={styles.meterFill} style={{ width: `${item.risk}%` }} />
          <span className={styles.tick} style={{ left: "40%" }} />
          <span className={styles.tick} style={{ left: "70%" }} />
        </span>
      </span>
      <span className={styles.mono}>{item.account_id}</span>
      <span className={styles.mono}>{item.merchant_id}</span>
      <span className={styles.amount}>
        {Number(item.amount).toFixed(2)}
        <span className={styles.currency}> {item.currency}</span>
      </span>
      <span className={styles.reason}>{item.reasons[0] ?? "—"}</span>
    </button>
  );
}

export function Feed({
  alerts,
  pendingCount,
  selectedId,
  loading,
  error,
  levelFilter,
  statusFilter,
  onLevel,
  onStatus,
  onSelect,
  onReleasePending,
  onScrollHold,
}: FeedProps) {
  const visible = alerts.filter((item) => matches(item, levelFilter, statusFilter));
  const nowMs = useNow();

  return (
    <section className={styles.feed}>
      <div className={styles.filters}>
        <FilterGroup
          options={[
            ["all", "All"],
            ["high", "High"],
            ["medium", "Medium"],
          ]}
          value={levelFilter}
          onChange={onLevel}
        />
        <FilterGroup
          options={[
            ["open", "Open"],
            ["reviewed", "Reviewed"],
            ["all", "All"],
          ]}
          value={statusFilter}
          onChange={onStatus}
        />
      </div>
      {pendingCount > 0 ? (
        <button type="button" className={styles.pending} onClick={onReleasePending}>
          {pendingCount} new
        </button>
      ) : null}
      <div
        className={styles.table}
        onScroll={(event) => {
          onScrollHold(event.currentTarget.scrollTop > 8);
        }}
      >
        <div className={styles.head}>
          <span>Time</span>
          <span>Level</span>
          <span>Risk</span>
          <span>Account</span>
          <span>Merchant</span>
          <span className={styles.amountHead}>Amount</span>
          <span>Reason</span>
        </div>
        {error ? (
          <p className={styles.state}>The ledger could not be loaded.</p>
        ) : loading ? (
          <p className={styles.state}>—</p>
        ) : visible.length === 0 ? (
          <div className={styles.state}>
            <p>The watch is quiet.</p>
            <code>make demo</code>
          </div>
        ) : (
          visible.map((item) => (
            <FeedRow
              key={item.id}
              item={item}
              selected={item.id === selectedId}
              fresh={false}
              nowMs={nowMs}
              onSelect={onSelect}
            />
          ))
        )}
      </div>
      <p className={styles.keys}>j k move · f confirm fraud · l mark legitimate · Esc clear</p>
    </section>
  );
}

function FilterGroup<T extends string>({
  options,
  value,
  onChange,
}: {
  options: [T, string][];
  value: T;
  onChange: (value: T) => void;
}) {
  return (
    <div className={styles.group}>
      {options.map(([id, label], index) => (
        <span key={id}>
          {index > 0 ? <span className={styles.comma}>, </span> : null}
          <button
            type="button"
            className={value === id ? styles.active : styles.filter}
            onClick={() => onChange(id)}
          >
            {label}
          </button>
        </span>
      ))}
    </div>
  );
}