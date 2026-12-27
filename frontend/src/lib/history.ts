import type { HistoryItem } from "../api/types";

export interface AxisPoint {
  id: string;
  amount: string;
  timestamp: string;
  risk_level: string | null;
}

export function buildHistoryAxis(
  history: HistoryItem[],
  current: { id: string; amount: string; timestamp: string },
): AxisPoint[] {
  const prior = history
    .filter((item) => item.id !== current.id)
    .slice()
    .sort((left, right) => {
      const delta = Date.parse(left.timestamp) - Date.parse(right.timestamp);
      if (delta !== 0) {
        return delta;
      }
      return left.id.localeCompare(right.id);
    });
  return [
    ...prior.map((item) => ({
      id: item.id,
      amount: item.amount,
      timestamp: item.timestamp,
      risk_level: item.risk_level,
    })),
    {
      id: current.id,
      amount: current.amount,
      timestamp: current.timestamp,
      risk_level: null,
    },
  ];
}
