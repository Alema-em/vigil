import { chromium } from "playwright";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const docs = path.join(root, "docs");
const url = process.env.DASHBOARD_URL ?? "http://127.0.0.1:8080";

const MODEL_REASONS = new Set([
  "amount is unusually high for this account",
  "payment arrived unusually soon after the previous one",
  "payment far from the account's home area",
  "merchant category is unusual for this account",
  "payment from a device not seen on this account",
  "many payments on this card in the last 10 minutes",
  "the payment looks unusual compared with recent normal traffic",
]);

async function waitForDemo(page) {
  await page.goto(url, { waitUntil: "networkidle" });
  await page.waitForFunction(
    () => {
      const text = document.body.innerText;
      return text.includes("HIGH") && !text.includes("Payments per second\n0.0");
    },
    { timeout: 60000 },
  );
}

async function findMixedHighAlertId(page) {
  const deadline = Date.now() + 60000;
  while (Date.now() < deadline) {
    const id = await page.evaluate(async (modelReasons) => {
      const model = new Set(modelReasons);
      let cursor = null;
      for (let pageIndex = 0; pageIndex < 5; pageIndex += 1) {
        const query = new URLSearchParams({ limit: "100", level: "high", status: "open" });
        if (cursor !== null) query.set("cursor", String(cursor));
        const response = await fetch(`/api/alerts?${query.toString()}`);
        if (!response.ok) return null;
        const body = await response.json();
        const match = (body.items ?? []).find((item) => {
          const reasons = item.reasons ?? [];
          return (
            item.level === "high" &&
            reasons.some((reason) => model.has(reason)) &&
            reasons.some((reason) => !model.has(reason))
          );
        });
        if (match) return match.id;
        if (!body.next_cursor) return null;
        cursor = body.next_cursor;
      }
      return null;
    }, [...MODEL_REASONS]);
    if (id !== null) return id;
    await page.waitForTimeout(1000);
  }
  throw new Error("no open HIGH alert with both a rule reason and a model reason");
}

async function selectAlert(page, alertId) {
  const row = page.locator(`[data-alert-id="${alertId}"]`);
  await row.scrollIntoViewIfNeeded();
  await row.click();
  await page.getByText("01 Why it was flagged").waitFor({ timeout: 10000 });
  await page.getByText("Payment time (simulated)").waitFor({ timeout: 10000 });
  await page.getByText("Filled mark: rule. Hollow mark: model.").waitFor({ timeout: 10000 });
}

async function capture(theme, filename, alertId) {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  await page.addInitScript((value) => {
    try {
      localStorage.setItem("vigil-theme", value);
    } catch {
      /* ignore */
    }
  }, theme);
  await waitForDemo(page);
  await selectAlert(page, alertId);
  await page.locator(`[data-alert-id="${alertId}"]`).scrollIntoViewIfNeeded();
  await page.waitForTimeout(800);
  await mkdir(docs, { recursive: true });
  await page.screenshot({ path: path.join(docs, filename), fullPage: false });
  await browser.close();
}

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
await waitForDemo(page);
const alertId = await findMixedHighAlertId(page);
await browser.close();

await capture("paper", "dashboard.png", alertId);
await capture("night", "dashboard-night.png", alertId);
await captureWordmark();

async function captureWordmark() {
  const shots = [];
  for (const theme of ["paper", "night"]) {
    const browser = await chromium.launch();
    const page = await browser.newPage({
      viewport: { width: 1440, height: 1000 },
      deviceScaleFactor: 2,
    });
    await page.addInitScript((value) => {
      try {
        localStorage.setItem("vigil-theme", value);
      } catch {
        /* ignore */
      }
    }, theme);
    await page.goto(url, { waitUntil: "networkidle" });
    const mark = page.getByRole("img", { name: "Vigil" });
    await mark.waitFor({ timeout: 10000 });
    shots.push(await mark.screenshot());
    await browser.close();
  }
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 800, height: 240 }, deviceScaleFactor: 1 });
  const paper = shots[0].toString("base64");
  const night = shots[1].toString("base64");
  await page.setContent(`<!doctype html>
    <html>
      <body style="margin:0;display:inline-flex;flex-direction:column">
        <div style="background:#f3efe7;padding:10px 12px"><img src="data:image/png;base64,${paper}" /></div>
        <div style="background:#131211;padding:10px 12px"><img src="data:image/png;base64,${night}" /></div>
      </body>
    </html>`);
  await mkdir(docs, { recursive: true });
  await page.locator("body").screenshot({ path: path.join(docs, "wordmark.png") });
  await browser.close();
}
