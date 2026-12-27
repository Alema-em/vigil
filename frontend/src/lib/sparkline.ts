export interface SparkPoint {
  x: number;
  y: number;
}

export function sparklinePoints(
  series: number[],
  width: number,
  height: number,
): SparkPoint[] {
  if (series.length === 0) {
    return [];
  }
  const min = Math.min(...series);
  const max = Math.max(...series);
  const flat = min === max;
  const peak = Math.max(max, 1);
  return series.map((value, index) => {
    const x = series.length === 1 ? 0 : (index / (series.length - 1)) * width;
    if (flat) {
      return { x, y: height / 2 };
    }
    const y = height - (value / peak) * (height - 2) - 1;
    return { x, y };
  });
}
