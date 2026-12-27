import { sparklinePoints } from "../lib/sparkline";
import styles from "./Sparkline.module.css";

interface SparklineProps {
  series: number[];
}

export function Sparkline({ series }: SparklineProps) {
  const width = 280;
  const height = 24;
  const points = sparklinePoints(series, width, height);
  if (points.length === 0) {
    return (
      <svg
        className={styles.spark}
        viewBox={`0 0 ${width} ${height}`}
        preserveAspectRatio="none"
        aria-hidden="true"
      >
        <line
          x1="0"
          y1={height / 2}
          x2={width}
          y2={height / 2}
          stroke="var(--hairline)"
          strokeWidth="1"
          strokeDasharray="2 3"
          vectorEffect="non-scaling-stroke"
        />
      </svg>
    );
  }
  const last = points[points.length - 1];
  return (
    <svg
      className={styles.spark}
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      <polyline
        fill="none"
        stroke="currentColor"
        strokeWidth="1"
        points={points.map((point) => `${point.x},${point.y}`).join(" ")}
        vectorEffect="non-scaling-stroke"
      />
      {last ? <circle cx={last.x} cy={last.y} r="1.5" fill="currentColor" /> : null}
    </svg>
  );
}
