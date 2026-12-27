import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const dist = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../dist");
const MARKERS = ["127.0.0.1:8000", "localhost:8000", "backend:8000", "/api/alerts", "/api/stats", "/ws/alerts"];

function walk(dir) {
  const files = [];
  for (const name of readdirSync(dir)) {
    const full = path.join(dir, name);
    if (statSync(full).isDirectory()) {
      files.push(...walk(full));
    } else {
      files.push(full);
    }
  }
  return files;
}

const hits = [];
for (const file of walk(dist)) {
  if (!/\.(js|css|html|json|svg)$/.test(file)) {
    continue;
  }
  const text = readFileSync(file, "utf8");
  for (const marker of MARKERS) {
    if (text.includes(marker)) {
      hits.push(`${path.relative(dist, file)}: ${marker}`);
    }
  }
}

if (hits.length > 0) {
  console.error("demo bundle still references the backend:");
  for (const hit of hits) {
    console.error(`  ${hit}`);
  }
  process.exit(1);
}

console.log("demo bundle has no backend URL references");
