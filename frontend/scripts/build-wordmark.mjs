/**
 * Rebuild the Vigil wordmark from Bodoni Moda outlines.
 * Run from frontend/: node scripts/build-wordmark.mjs
 * Only needed when the mark design changes. Variant A is the committed default.
 */
import { decompress } from "wawoff2";
import opentype from "opentype.js";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fontPath = path.join(
  root,
  "node_modules/@fontsource-variable/bodoni-moda/files/bodoni-moda-latin-opsz-normal.woff2",
);

const VARIANTS = {
  A: { weight: 500, tracking: 20, label: "tightest tracking, weight 500" },
  B: { weight: 400, tracking: 80, label: "medium tracking, weight 400" },
  C: { weight: 620, tracking: 140, label: "open tracking, weight 620" },
};

const LETTERS = ["V", "\u0131", "g", "\u0131", "l"];

async function loadFont() {
  const woff2 = await readFile(fontPath);
  const ttf = Buffer.from(await decompress(woff2));
  return opentype.parse(ttf.buffer.slice(ttf.byteOffset, ttf.byteOffset + ttf.byteLength));
}

function buildMark(font, variant) {
  const size = 100;
  const variation = { wght: variant.weight, opsz: 96 };
  const baseline = 78;
  let x = 8;
  const paths = [];
  const positions = [];
  let minY = baseline;
  let maxY = baseline;

  for (let i = 0; i < LETTERS.length; i += 1) {
    const char = LETTERS[i];
    const glyph = font.charToGlyph(char);
    const drawn = glyph.getPath(x, baseline, size, { kerning: false, variation });
    const box = drawn.getBoundingBox();
    minY = Math.min(minY, box.y1);
    maxY = Math.max(maxY, box.y2);
    paths.push(drawn.toPathData(2));
    const advance = (glyph.advanceWidth / font.unitsPerEm) * size;
    positions.push({ x, advance });
    const next = LETTERS[i + 1];
    const kern = next ? font.getKerningValue(glyph, font.charToGlyph(next)) : 0;
    x += advance + (kern / font.unitsPerEm) * size + (variant.tracking / font.unitsPerEm) * size;
  }

  const firstI = positions[1];
  const secondI = positions[3];
  const last = positions[4];
  const dotted = font.charToGlyph("i");
  dotted.getPath(0, 0, size, { variation });
  const dottedBox = dotted.getBoundingBox();
  const scale = size / font.unitsPerEm;
  const firstIPath = font.charToGlyph("\u0131").getPath(firstI.x, baseline, size, { variation });
  const verticalXs = [];
  let previous = null;
  for (const command of firstIPath.commands) {
    if (
      previous &&
      command.x !== undefined &&
      previous.x === command.x &&
      previous.y !== command.y
    ) {
      verticalXs.push(command.x);
    }
    if (command.x !== undefined) {
      previous = command;
    }
  }
  const stemEdges = [...new Set(verticalXs)].sort((a, b) => a - b);
  const stemLeft = stemEdges[1];
  const stemRight = stemEdges[stemEdges.length - 2];
  const stemWidth = stemRight - stemLeft;
  const stemCx = (stemLeft + stemRight) / 2;
  const vBox = font.charToGlyph("V").getPath(positions[0].x, baseline, size, { variation }).getBoundingBox();
  const gBox = font.charToGlyph("g").getPath(positions[2].x, baseline, size, { variation }).getBoundingBox();
  const lBox = font.charToGlyph("l").getPath(last.x, baseline, size, { variation }).getBoundingBox();
  const overshoot = 1.25;
  const ringTop = lBox.y1 - overshoot;
  const leftLimit = vBox.x2 + stemWidth;
  const rightLimit = gBox.x1 - stemWidth;
  const ringDiameter = Math.min(stemCx - leftLimit, rightLimit - stemCx) * 2;
  const dotCx = stemCx;
  const dotCy = ringTop + ringDiameter / 2;
  const secondCx = secondI.x + ((dottedBox.x1 + dottedBox.x2) / 2) * scale;
  const secondCy = baseline - ((dottedBox.y2 + 920) / 2) * scale;
  const ruleX1 = last.x + last.advance - 2;
  const ruleX2 = ruleX1 + 46;
  const ruleY = baseline + 1.5;
  const width = Number((ruleX2 + 8).toFixed(2));
  const viewY = Number((minY - 6).toFixed(2));
  const height = Number((maxY - viewY + 6).toFixed(2));
  const headerHeight = 22;
  const headerScale = headerHeight / height;
  const visualAtHeader = ringDiameter * headerScale;
  const glyphSize = Number(((visualAtHeader - 1.25) / 0.75).toFixed(3));

  const svg = [
    '<?xml version="1.0" encoding="UTF-8"?>',
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 ${viewY} ${width} ${height}" fill="none">`,
    '  <g fill="currentColor">',
    ...paths.map((d) => `    <path d="${d}"/>`),
    `    <circle cx="${secondCx.toFixed(2)}" cy="${secondCy.toFixed(2)}" r="3.1"/>`,
    "  </g>",
    `  <line x1="${ruleX1.toFixed(2)}" y1="${ruleY.toFixed(2)}" x2="${ruleX2.toFixed(2)}" y2="${ruleY.toFixed(2)}" stroke="currentColor" stroke-opacity="0.14" stroke-width="1"/>`,
    "</svg>",
    "",
  ].join("\n");

  return {
    svg,
    paths,
    width,
    height,
    viewY,
    secondCx,
    secondCy,
    ruleX1,
    ruleX2,
    ruleY,
    dotCx,
    dotCy,
    glyphSize,
    ringDiameter,
  };
}

function wordmarkComponent(mark) {
  const pathJsx = mark.paths.map((d) => `          <path d="${d}" />`).join("\n");
  return `/* Generated by scripts/build-wordmark.mjs. Do not edit by hand. */
import type { StreamStatus } from "../api/types";
import { WatchGlyph } from "./WatchGlyph";
import styles from "./Wordmark.module.css";

export const WORDMARK_VARIANT = "A";

interface WordmarkProps {
  status: StreamStatus;
  flaggedLastMinute: number;
  height?: number;
}

export function Wordmark({ status, flaggedLastMinute, height = 22 }: WordmarkProps) {
  const scale = height / ${mark.height};
  const visual = ${mark.ringDiameter.toFixed(2)} * scale;
  const glyph = Math.max(3, (visual - 1.25) / 0.75);
  return (
    <span
      className={styles.mark}
      style={{ height, width: ${mark.width} * scale }}
      role="img"
      aria-label="Vigil"
      data-mark-height="${mark.height}"
      data-ring-diameter="${mark.ringDiameter.toFixed(2)}"
      data-dot-cx="${mark.dotCx.toFixed(2)}"
      data-dot-cy="${mark.dotCy.toFixed(2)}"
      data-view-y="${mark.viewY}"
    >
      <svg
        viewBox="0 ${mark.viewY} ${mark.width} ${mark.height}"
        width={${mark.width} * scale}
        height={height}
        aria-hidden="true"
      >
        <g fill="currentColor">
${pathJsx}
          <circle cx={${mark.secondCx.toFixed(2)}} cy={${mark.secondCy.toFixed(2)}} r={3.1} />
        </g>
        <line
          x1={${mark.ruleX1.toFixed(2)}}
          y1={${mark.ruleY.toFixed(2)}}
          x2={${mark.ruleX2.toFixed(2)}}
          y2={${mark.ruleY.toFixed(2)}}
          stroke="currentColor"
          strokeOpacity={0.14}
          strokeWidth={1}
        />
      </svg>
      <span
        className={styles.eye}
        style={{
          left: ${mark.dotCx.toFixed(2)} * scale - glyph / 2,
          top: (${mark.dotCy.toFixed(2)} - ${mark.viewY}) * scale - glyph / 2,
          width: glyph,
          height: glyph,
        }}
      >
        <WatchGlyph
          status={status}
          flaggedLastMinute={flaggedLastMinute}
          size={glyph}
          decorative
        />
      </span>
    </span>
  );
}
`;
}

const font = await loadFont();
const built = Object.fromEntries(
  Object.entries(VARIANTS).map(([key, variant]) => [key, buildMark(font, variant)]),
);
const chosen = built.A;

await mkdir(path.join(root, "src/assets"), { recursive: true });
await writeFile(path.join(root, "src/assets/wordmark.svg"), chosen.svg);
await writeFile(path.join(root, "src/components/Wordmark.tsx"), wordmarkComponent(chosen));

const labDir = path.join(root, "wordmark-lab");
await mkdir(labDir, { recursive: true });
for (const [key, mark] of Object.entries(built)) {
  await writeFile(path.join(labDir, `wordmark-${key.toLowerCase()}.svg`), mark.svg);
}

const sections = ["paper", "night"]
  .map((theme) => {
    const rows = [22, 44]
      .map((size) => {
        const figures = ["A", "B", "C"]
          .map((key) => {
            const svg = built[key].svg.replace("currentColor", "currentColor");
            return `<figure><div class="mark h${size}">${svg}</div><figcaption>${key}: ${VARIANTS[key].label}</figcaption></figure>`;
          })
          .join("");
        return `<div class="row">${figures}</div>`;
      })
      .join("");
    return `<section class="${theme}"><h1>${theme}</h1>${rows}</section>`;
  })
  .join("");

const lab = `<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <title>Vigil wordmark lab</title>
    <style>
      body { margin: 0; font-family: sans-serif; }
      section { padding: 32px; }
      .paper { background: #f3efe7; color: #1b1a17; }
      .night { background: #131211; color: #ece7dc; }
      .row { display: flex; gap: 48px; align-items: flex-end; margin: 24px 0; }
      figure { margin: 0; }
      figcaption { margin-top: 8px; font-size: 12px; }
      .mark svg { display: block; height: 100%; width: auto; }
      .h22 { height: 22px; }
      .h44 { height: 44px; }
    </style>
  </head>
  <body>
    ${sections}
  </body>
</html>
`;
await writeFile(path.join(root, "wordmark-lab.html"), lab);
console.log("wrote variant A wordmark and lab page");
