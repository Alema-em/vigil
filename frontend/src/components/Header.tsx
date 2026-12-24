import type { StreamStatus } from "../api/types";
import type { ThemeName } from "../hooks/useTheme";
import styles from "./Header.module.css";

interface HeaderProps {
  status: StreamStatus;
  modelReady: boolean | null;
  theme: ThemeName;
  onToggleTheme: () => void;
}

function statusLabel(status: StreamStatus): string {
  if (status === "watching") return "Watching";
  if (status === "reconnecting") return "Reconnecting";
  return "Offline";
}

export function Header({ status, modelReady, theme, onToggleTheme }: HeaderProps) {
  const live = status === "watching";
  return (
    <header className={styles.header}>
      <div className={styles.brand}>
        <span className={`${styles.watch} ${live ? styles.live : ""}`} aria-hidden="true" />
        <span className={styles.word}>Vigil</span>
      </div>
      <div className={styles.meta}>
        <span className={styles.label}>{statusLabel(status)}</span>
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
