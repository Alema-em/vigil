import { describe, expect, it } from "vitest";
import appCss from "../App.module.css?raw";
import detailCss from "../components/Detail.module.css?raw";
import feedCss from "../components/Feed.module.css?raw";
import headerCss from "../components/Header.module.css?raw";
import sparklineCss from "../components/Sparkline.module.css?raw";
import statsCss from "../components/StatsStrip.module.css?raw";
import watchCss from "../components/WatchGlyph.module.css?raw";
import wordmarkCss from "../components/Wordmark.module.css?raw";
import fontsCss from "../styles/fonts.css?raw";
import globalCss from "../styles/global.css?raw";
import tokensCss from "../styles/tokens.css?raw";

const BANNED = [
  "Newsreader",
  "Instrument Sans",
  "IBM Plex",
  "Inter",
  "Roboto",
  "Arial",
  "Fraunces",
  "Playfair",
  "Instrument Serif",
  "Space Grotesk",
  "Space Mono",
  "JetBrains Mono",
  "Geist",
  "DM Sans",
  "DM Mono",
  "Manrope",
  "Plus Jakarta",
  "Outfit",
  "Sora",
  "Poppins",
  "system-ui",
];

const FILES: Record<string, string> = {
  "App.module.css": appCss,
  "Detail.module.css": detailCss,
  "Feed.module.css": feedCss,
  "Header.module.css": headerCss,
  "Sparkline.module.css": sparklineCss,
  "StatsStrip.module.css": statsCss,
  "WatchGlyph.module.css": watchCss,
  "Wordmark.module.css": wordmarkCss,
  "fonts.css": fontsCss,
  "global.css": globalCss,
  "tokens.css": tokensCss,
};

describe("font stack", () => {
  it("does not declare a banned family in source styles", () => {
    for (const [file, text] of Object.entries(FILES)) {
      expect(text.length).toBeGreaterThan(0);
      for (const name of BANNED) {
        expect(text, `${file} contains ${name}`).not.toContain(name);
      }
    }
  });

  it("turns off Caslon discretionary and historical ligatures", () => {
    expect(fontsCss).toContain(
      "font-variant-ligatures: common-ligatures no-discretionary-ligatures no-historical-ligatures;",
    );
    expect(fontsCss).toContain('font-feature-settings: "dlig" 0, "hlig" 0, "liga" 0, "clig" 0;');
    expect(tokensCss).toContain('--font-serif: "Libre Caslon Text", serif;');
  });
});
