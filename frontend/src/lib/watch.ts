import type { StreamStatus } from "../api/types";

export type LidState = "open" | "half" | "closed";

export const PUPIL_MIN = 0.6;
export const PUPIL_MAX = 3.4;
export const FAVICON_THROTTLE_MS = 2000;

export function pupilRadius(flaggedLastMinute: number, connected: boolean): number {
  const flagged = Number.isFinite(flaggedLastMinute) ? Math.max(0, flaggedLastMinute) : 0;
  const t = Math.min(1, Math.max(0, Math.log(1 + flagged) / Math.log(1 + 120)));
  const raw = PUPIL_MAX * t;
  if (!connected) {
    return raw;
  }
  return Math.max(PUPIL_MIN, raw);
}

export function lidForStatus(status: StreamStatus): LidState {
  if (status === "watching") {
    return "open";
  }
  if (status === "reconnecting") {
    return "half";
  }
  return "closed";
}

export function pupilLevel(flaggedLastMinute: number, connected: boolean): number {
  const radius = pupilRadius(flaggedLastMinute, connected);
  const t = (radius - PUPIL_MIN) / (PUPIL_MAX - PUPIL_MIN);
  return Math.min(4, Math.max(0, Math.round(t * 4)));
}

export function watchLabel(status: StreamStatus, flaggedLastMinute: number): string {
  if (status === "watching") {
    return `Watching, ${flaggedLastMinute} flagged in the last minute`;
  }
  if (status === "reconnecting") {
    return `Reconnecting, ${flaggedLastMinute} flagged in the last minute`;
  }
  return "Offline";
}

export function faviconInk(prefersDark: boolean): string {
  return prefersDark ? "#ece7dc" : "#1b1a17";
}

export function faviconSvg(options: {
  pupil: number;
  lid: LidState;
  ink: string;
}): string {
  const pupil = options.lid === "closed" ? 0 : options.pupil;
  const lidY = options.lid === "half" ? 8 : 8;
  const lid =
    options.lid === "open"
      ? ""
      : `<line x1="2.2" y1="${lidY}" x2="13.8" y2="${lidY}" stroke="${options.ink}" stroke-width="1.25" />`;
  const pupilMark =
    pupil > 0
      ? `<circle cx="8" cy="8" r="${pupil.toFixed(3)}" fill="${options.ink}" />`
      : "";
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6" fill="none" stroke="${options.ink}" stroke-width="1.25"/>${pupilMark}${lid}</svg>`;
}

export function faviconDataUrl(svg: string): string {
  return `data:image/svg+xml,${encodeURIComponent(svg)}`;
}

export function createFaviconThrottle(
  apply: (href: string) => void,
  now: () => number = () => Date.now(),
): (href: string) => void {
  let lastApplied = Number.NEGATIVE_INFINITY;
  let lastHref = "";
  let pending: string | null = null;
  let timer: ReturnType<typeof setTimeout> | null = null;

  const flush = () => {
    timer = null;
    if (pending === null || pending === lastHref) {
      pending = null;
      return;
    }
    lastHref = pending;
    lastApplied = now();
    apply(pending);
    pending = null;
  };

  return (href: string) => {
    if (href === lastHref && pending === null) {
      return;
    }
    const elapsed = now() - lastApplied;
    if (elapsed >= FAVICON_THROTTLE_MS) {
      if (timer !== null) {
        clearTimeout(timer);
        timer = null;
      }
      pending = null;
      lastHref = href;
      lastApplied = now();
      apply(href);
      return;
    }
    pending = href;
    if (timer === null) {
      timer = setTimeout(flush, FAVICON_THROTTLE_MS - elapsed);
    }
  };
}
