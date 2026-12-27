import type { StreamStatus } from "../api/types";
import type { ThemeName } from "../hooks/useTheme";
import { WatchGlyph } from "./WatchGlyph";
import { Wordmark } from "./Wordmark";
import styles from "./Header.module.css";

interface HeaderProps {
  status: StreamStatus;
  modelReady: boolean | null;
  flaggedLastMinute: number;
  theme: ThemeName;
  onToggleTheme: () => void;
}

function statusLabel(status: StreamStatus): string {
  if (status === "watching") return "Watching";
  if (status === "reconnecting") return "Reconnecting";
  return "Offline";
}

export function Header({
  status,
  modelReady,
  flaggedLastMinute,
  theme,
  onToggleTheme,
}: HeaderProps) {
  return (
    <header className={styles.header}>
      <div className={styles.brand}>
        <Wordmark status={status} flaggedLastMinute={flaggedLastMinute} height={22} />
      </div>
      <div className={styles.meta}>
        <span className={styles.status}>
          <WatchGlyph status={status} flaggedLastMinute={flaggedLastMinute} size={16} />
          <span className={styles.label}>{statusLabel(status)}</span>
        </span>
        <span className={styles.label}>
          {modelReady === null ? "—" : modelReady ? "Model ready" : "Model missing"}
        </span>
        <button type="button" className={styles.toggle} onClick={onToggleTheme}>
          {theme === "paper" ? "Night" : "Paper"}
        </button>
      </div>
    </header>
  );
}
