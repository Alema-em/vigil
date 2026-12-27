import { useEffect, useRef } from "react";
import type { StreamStatus } from "../api/types";
import {
  createFaviconThrottle,
  faviconDataUrl,
  faviconInk,
  faviconSvg,
  lidForStatus,
  pupilLevel,
  pupilRadius,
} from "../lib/watch";

function setFavicon(href: string): void {
  let link = document.querySelector<HTMLLinkElement>("link[rel='icon']");
  if (!link) {
    link = document.createElement("link");
    link.rel = "icon";
    document.head.appendChild(link);
  }
  link.type = "image/svg+xml";
  link.href = href;
}

export function useFavicon(status: StreamStatus, flaggedLastMinute: number): void {
  const pushRef = useRef<((href: string) => void) | null>(null);

  useEffect(() => {
    pushRef.current = createFaviconThrottle(setFavicon);
  }, []);

  useEffect(() => {
    const lid = lidForStatus(status);
    const connected = status !== "offline";
    const level = pupilLevel(flaggedLastMinute, connected);
    const pupil = pupilRadius(level === 0 ? 0 : flaggedLastMinute, connected);
    const quantized =
      lid === "closed" ? 0 : 0.6 + (level / 4) * (3.4 - 0.6);
    const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    const svg = faviconSvg({
      pupil: lid === "closed" ? 0 : quantized || pupil,
      lid,
      ink: faviconInk(dark),
    });
    pushRef.current?.(faviconDataUrl(svg));
  }, [status, flaggedLastMinute]);
}
