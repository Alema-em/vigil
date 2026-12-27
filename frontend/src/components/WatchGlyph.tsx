import type { StreamStatus } from "../api/types";
import { lidForStatus, pupilRadius, watchLabel } from "../lib/watch";
import styles from "./WatchGlyph.module.css";

interface WatchGlyphProps {
  status: StreamStatus;
  flaggedLastMinute: number;
  size?: number;
  decorative?: boolean;
}

export function WatchGlyph({
  status,
  flaggedLastMinute,
  size = 16,
  decorative = false,
}: WatchGlyphProps) {
  const connected = status !== "offline";
  const lid = lidForStatus(status);
  const pupil = lid === "closed" ? 0 : pupilRadius(flaggedLastMinute, connected);

  return (
    <svg
      className={`${styles.glyph} ${lid === "open" ? styles.breathe : ""}`}
      width={size}
      height={size}
      viewBox="0 0 16 16"
      role={decorative ? undefined : "img"}
      aria-hidden={decorative ? true : undefined}
      aria-label={decorative ? undefined : watchLabel(status, flaggedLastMinute)}
    >
      <circle
        cx="8"
        cy="8"
        r="6"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.25"
        vectorEffect="non-scaling-stroke"
      />
      {pupil > 0 ? (
        <circle className={styles.pupil} cx="8" cy="8" r={pupil} fill="currentColor" />
      ) : null}
      {lid === "open" ? null : (
        <line
          x1="2.2"
          y1="8"
          x2="13.8"
          y2="8"
          stroke="currentColor"
          strokeWidth="1.25"
          vectorEffect="non-scaling-stroke"
        />
      )}
    </svg>
  );
}
