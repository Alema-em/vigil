interface SparklineProps {
  series: number[];
}

export function Sparkline({ series }: SparklineProps) {
  const width = 120;
  const height = 24;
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
    <svg width={width} height={height} aria-hidden="true">
      <polyline
        fill="none"
        stroke="currentColor"
        strokeWidth="1"
        points={points}
      />
      <circle cx={lastX} cy={lastY} r="1.5" fill="currentColor" />
    </svg>
  );
}
