import styles from "./Sparkline.module.css";

interface SparklineProps {
  series: number[];
}

export function Sparkline({ series }: SparklineProps) {
  const width = 280;
  const height = 24;
  const idle = series.length === 0 || series.every((value) => value === 0);
  if (idle) {
    const y = height - 1;
    return (
      <svg
        className={styles.spark}
        viewBox={`0 0 ${width} ${height}`}
        preserveAspectRatio="none"
        aria-hidden="true"
      >
        <line
          x1="0"
          y1={y}
          x2={width}
          y2={y}
          stroke="var(--hairline)"
          strokeWidth="1"
          strokeDasharray="2 3"
          vectorEffect="non-scaling-stroke"
        />
      </svg>
    );
  }
  const max = Math.max(1, ...series);
  const points = series
    .map((value, index) => {
      const x = series.length <= 1 ? 0 : (index / (series.length - 1)) * width;
      const y = height - (value / max) * (height - 2) - 1;
      return `${x},${y}`;
    })
    .join(" ");
  const last = series[series.length - 1] ?? 0;
  const lastX = width;
  const lastY = height - (last / max) * (height - 2) - 1;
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
        points={points}
        vectorEffect="non-scaling-stroke"
      />
      <circle cx={lastX} cy={lastY} r="1.5" fill="currentColor" />
    </svg>
  );
}
