import { chromium } from "playwright";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const docs = path.join(root, "docs");
const url = process.env.DASHBOARD_URL ?? "http://127.0.0.1:8080";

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

async function selectHighRisk(page) {
  const row = page.getByRole("button").filter({ hasText: "HIGH" }).filter({ hasText: "USD" }).first();
  await row.click();
  await page.getByText("01 Why it was flagged").waitFor({ timeout: 10000 });
  await page.getByText("Payment time (simulated)").waitFor({ timeout: 10000 });
}

async function capture(theme, filename) {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await page.addInitScript((value) => {
    try {
      localStorage.setItem("vigil-theme", value);
    } catch {
      /* ignore */
    }
  }, theme);
  await waitForDemo(page);
  await selectHighRisk(page);
  await page.waitForTimeout(800);
  await mkdir(docs, { recursive: true });
  await page.screenshot({ path: path.join(docs, filename), fullPage: false });
  await browser.close();
}

await capture("paper", "dashboard.png");
await capture("night", "dashboard-night.png");
