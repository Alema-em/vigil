export const BACKOFF_CAP_MS = 15_000;

export function backoffMs(attempt: number, capMs: number = BACKOFF_CAP_MS): number {
  const safe = Math.max(0, attempt);
  return Math.min(capMs, 1000 * 2 ** safe);
}
