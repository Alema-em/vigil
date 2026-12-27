import { describe, expect, it } from "vitest";
import clientSrc from "../api/client.ts?raw";
import streamSrc from "../hooks/useAlertStream.ts?raw";
import decodeSrc from "./decode.ts?raw";
import replaySrc from "./replay.ts?raw";
import typesSrc from "./types.ts?raw";

const BACKEND_MARKERS = ["127.0.0.1:8000", "localhost:8000", "backend:8000"];

describe("demo adapter sources", () => {
  it("keeps the replay adapter free of backend hosts", () => {
    const files = {
      "demo/replay.ts": replaySrc,
      "demo/decode.ts": decodeSrc,
      "demo/types.ts": typesSrc,
      "api/client.ts": clientSrc,
      "hooks/useAlertStream.ts": streamSrc,
    };
    for (const [name, text] of Object.entries(files)) {
      for (const marker of BACKEND_MARKERS) {
        expect(text.includes(marker), `${name} contains ${marker}`).toBe(false);
      }
    }
  });
});
