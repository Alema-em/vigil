import type { AlertDetail, LinkedAccounts } from "../api/types";
import { formatAlertNo, formatAxisTime, formatPaymentTime } from "../lib/format";
import { buildHistoryAxis } from "../lib/history";
import { layoutLinkedAccounts } from "../lib/links";
import { isModelReason } from "../lib/reasons";
import styles from "./Detail.module.css";

interface DetailProps {
  detail: AlertDetail | null;
  loading: boolean;
  emptyFeed: boolean;
  onConfirm: () => void;
  onLegitimate: () => void;
  onSelectAlert?: (id: number) => void;
}

export function Detail({
  detail,
  loading,
  emptyFeed,
  onConfirm,
  onLegitimate,
  onSelectAlert,
}: DetailProps) {
  if (loading) {
    return (
      <aside className={styles.sheet}>
        <p className={styles.state}>—</p>
      </aside>
    );
  }
  if (!detail) {
    return (
      <aside className={styles.sheet}>
        {emptyFeed ? <p className={styles.state}>Select a line in the ledger.</p> : null}
      </aside>
    );
  }

  const { alert, transaction, account_history: history } = detail;
  const resolved =
    alert.status === "open"
      ? null
      : alert.status === "true_positive"
        ? "Confirmed fraud"
        : "Marked legitimate";

  return (
    <aside className={styles.sheet}>
      <div className={styles.body}>
        <div className={styles.kicker}>{formatAlertNo(alert.id)}</div>
        {resolved ? <div className={styles.resolved}>{resolved}</div> : null}
        <div className={styles.risk}>{alert.risk}</div>
        <section>
          <h2 className={styles.h}>01 Why it was flagged</h2>
          <ul className={styles.reasons}>
            {alert.reasons.map((reason) => (
              <li key={reason}>
                <span
                  className={`${styles.mark} ${isModelReason(reason) ? styles.hollow : styles.fill}`}
                />
                {reason}
              </li>
            ))}
          </ul>
          <p className={styles.legend}>Filled mark: rule. Hollow mark: model.</p>
        </section>
        <section>
          <h2 className={styles.h}>02 The payment</h2>
          <dl className={styles.dl}>
            <dt>Amount</dt>
            <dd>
              {transaction.amount} {transaction.currency}
            </dd>
            <dt>Merchant</dt>
            <dd>
              {transaction.merchant_id} · {transaction.merchant_category}
            </dd>
            <dt>Card</dt>
            <dd>{transaction.card_id}</dd>
            <dt>Account</dt>
            <dd>{transaction.account_id}</dd>
            <dt>Device</dt>
            <dd>{transaction.device_id}</dd>
            <dt>Location</dt>
            <dd>
              {transaction.lat.toFixed(4)}, {transaction.lon.toFixed(4)}
            </dd>
            <dt>Payment time (simulated)</dt>
            <dd>{formatPaymentTime(transaction.timestamp)}</dd>
          </dl>
        </section>
        <section>
          <h2 className={styles.h}>03 Account history</h2>
          <HistoryAxis
            history={history}
            currentId={transaction.id}
            currentAmount={transaction.amount}
            currentTimestamp={transaction.timestamp}
          />
        </section>
        {detail.linked_accounts ? (
          <LinkedAccountsSection
            linked={detail.linked_accounts}
            currentAccountId={transaction.account_id}
            onSelectAlert={onSelectAlert}
          />
        ) : null}
      </div>
      <div className={styles.actions}>
        <button type="button" className={styles.primary} onClick={onConfirm}>
          Confirm fraud
        </button>
        <button type="button" className={styles.secondary} onClick={onLegitimate}>
          Mark legitimate
        </button>
      </div>
    </aside>
  );
}

function LinkedAccountsSection({
  linked,
  currentAccountId,
  onSelectAlert,
}: {
  linked: LinkedAccounts;
  currentAccountId: string;
  onSelectAlert?: (id: number) => void;
}) {
  const layout = layoutLinkedAccounts(
    linked.accounts.map((row) => row.account_id),
    linked.shared_device_ids,
  );
  return (
    <section>
      <h2 className={styles.h}>04 Linked accounts</h2>
      <svg
        className={styles.links}
        width="100%"
        height={layout.height}
        viewBox={`0 0 ${layout.width} ${layout.height}`}
        aria-hidden="true"
      >
        {layout.nodes.map((node) =>
          node.kind === "account" ? (
            <circle
              key={`a-${node.id}`}
              cx={node.x}
              cy={node.y}
              r={node.id === currentAccountId ? 5 : 4}
              fill={node.id === currentAccountId ? "var(--ink)" : "none"}
              stroke="currentColor"
              strokeWidth="1"
            />
          ) : (
            <rect
              key={`d-${node.id}`}
              x={node.x - 4}
              y={node.y - 4}
              width="8"
              height="8"
              fill="none"
              stroke="currentColor"
              strokeWidth="1"
            />
          ),
        )}
      </svg>
      <ul className={styles.linkList}>
        {linked.accounts.map((row) => (
          <li key={row.account_id}>
            {row.latest_alert_id !== null && onSelectAlert ? (
              <button
                type="button"
                onClick={() => {
                  const alertId = row.latest_alert_id;
                  if (alertId !== null) onSelectAlert(alertId);
                }}
              >
                {row.account_id}
              </button>
            ) : (
              <span>{row.account_id}</span>
            )}
          </li>
        ))}
      </ul>
      <p className={styles.legend}>
        {linked.open_alert_count} open alert{linked.open_alert_count === 1 ? "" : "s"} on these
        accounts.
      </p>
    </section>
  );
}

function HistoryAxis({
  history,
  currentId,
  currentAmount,
  currentTimestamp,
}: {
  history: AlertDetail["account_history"];
  currentId: string;
  currentAmount: string;
  currentTimestamp: string;
}) {
  const points = buildHistoryAxis(history, {
    id: currentId,
    amount: currentAmount,
    timestamp: currentTimestamp,
  });
  const amounts = points.map((item) => Number(item.amount));
  const max = Math.max(1, ...amounts);
  const width = 280;
  const first = points[0];
  const last = points[points.length - 1];
  return (
    <div>
      <svg width="100%" height="48" viewBox={`0 0 ${width} 48`} aria-hidden="true">
        <line x1="0" y1="32" x2={width} y2="32" stroke="currentColor" strokeWidth="1" />
        {points.map((item, index) => {
          const x = points.length <= 1 ? width : (index / (points.length - 1)) * width;
          const r = 2 + (Number(item.amount) / max) * 5;
          const flagged = item.risk_level === "high" || item.risk_level === "medium";
          const color =
            item.risk_level === "high"
              ? "var(--vermilion)"
              : item.risk_level === "medium"
                ? "var(--ochre)"
                : "currentColor";
          return (
            <circle
              key={`${item.id}-${index}`}
              cx={x}
              cy={32}
              r={r}
              fill={flagged ? color : "none"}
              stroke={item.id === currentId ? "var(--ink)" : color}
              strokeWidth={item.id === currentId ? 1.5 : 1}
            />
          );
        })}
      </svg>
      <div className={styles.ends}>
        <span>{first ? formatAxisTime(first.timestamp) : "—"}</span>
        <span>{last ? formatAxisTime(last.timestamp) : "—"}</span>
      </div>
    </div>
  );
}
