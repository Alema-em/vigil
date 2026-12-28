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
    async () => {
      const text = document.body.innerText;
      if (!text.includes("HIGH")) return false;
      const response = await fetch("/api/stats");
      if (!response.ok) return false;
      const body = await response.json();
      return Number(body.transactions_per_second) > 0;
    },
    { timeout: 60000 },
  );
}

async function findRingAlertId(page) {
  const deadline = Date.now() + 90000;
  while (Date.now() < deadline) {
    const id = await page.evaluate(async () => {
      let cursor = null;
      for (let pageIndex = 0; pageIndex < 8; pageIndex += 1) {
        const query = new URLSearchParams({ limit: "100", status: "open" });
        if (cursor !== null) query.set("cursor", String(cursor));
        const response = await fetch(`/api/alerts?${query.toString()}`);
        if (!response.ok) return null;
        const body = await response.json();
        for (const item of body.items ?? []) {
          const reasons = item.reasons ?? [];
          if (!reasons.some((reason) => String(reason).includes("device used by"))) {
            continue;
          }
          const detail = await fetch(`/api/alerts/${item.id}`);
          if (!detail.ok) continue;
          const payload = await detail.json();
          const paymentDevice = String(payload.transaction?.device_id ?? "");
          if (
            payload.linked_accounts &&
            (payload.linked_accounts.accounts ?? []).length >= 2 &&
            paymentDevice.startsWith("dev_ring_")
          ) {
            return item.id;
          }
        }
        if (!body.next_cursor) return null;
        cursor = body.next_cursor;
      }
      return null;
    });
    if (id !== null) return id;
    await page.waitForTimeout(1000);
  }
  throw new Error("no open ring alert with linked accounts");
}

async function selectAlert(page, alertId) {
  const row = page.locator(`[data-alert-id="${alertId}"]`);
  await row.scrollIntoViewIfNeeded();
  await row.click();
  await page.getByText("01 Why it was flagged").waitFor({ timeout: 10000 });
  await page.getByText("Payment time (simulated)").waitFor({ timeout: 10000 });
  await page.getByText("Filled mark: rule. Hollow mark: model.").waitFor({ timeout: 10000 });
  await page.getByText("04 Linked accounts").waitFor({ timeout: 10000 });
  await page.locator("aside").evaluate((sheet) => {
    sheet.scrollTop = sheet.scrollHeight;
  });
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
  await page.locator("aside").evaluate((sheet) => {
    sheet.scrollTop = sheet.scrollHeight;
  });
  await page.waitForTimeout(800);
  await mkdir(docs, { recursive: true });
  await page.screenshot({ path: path.join(docs, filename), fullPage: false });
  await browser.close();
}

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
await waitForDemo(page);
const alertId = await findRingAlertId(page);
await browser.close();

await capture("paper", "dashboard.png", alertId);
await capture("night", "dashboard-night.png", alertId);
await captureWordmark();
await captureWordmarkVariants();

async function captureWordmark() {
  const shots = [];
  for (const theme of ["paper", "night"]) {
    const browser = await chromium.launch();
    const page = await browser.newPage({
      viewport: { width: 1600, height: 700 },
      deviceScaleFactor: 4,
    });
    await page.addInitScript((value) => {
      try {
        localStorage.setItem("vigil-theme", value);
      } catch {
        /* ignore */
      }
    }, theme);
    await page.goto(url, { waitUntil: "networkidle" });
    await page.getByRole("img", { name: "Vigil" }).waitFor({ timeout: 10000 });
    await page.evaluate((value) => {
      const source = document.querySelector('[aria-label="Vigil"]');
      if (!(source instanceof HTMLElement)) {
        throw new Error("wordmark missing");
      }
      const height = 140;
      const markHeight = Number(source.dataset.markHeight);
      const ringDiameter = Number(source.dataset.ringDiameter);
      const dotCx = Number(source.dataset.dotCx);
      const dotCy = Number(source.dataset.dotCy);
      const viewY = Number(source.dataset.viewY);
      const scale = height / markHeight;
      const visual = ringDiameter * scale;
      const glyph = Math.max(3, (visual - 1.25) / 0.75);
      const clone = source.cloneNode(true);
      if (!(clone instanceof HTMLElement)) {
        throw new Error("wordmark clone failed");
      }
      clone.style.height = `${height}px`;
      clone.style.width = `${source.getBoundingClientRect().width * (height / source.getBoundingClientRect().height)}px`;
      const svg = clone.querySelector("svg");
      if (svg) {
        svg.setAttribute("width", String(Number(svg.getAttribute("width")) * (height / source.getBoundingClientRect().height)));
        svg.setAttribute("height", String(height));
      }
      const eye = clone.querySelector("span");
      if (eye instanceof HTMLElement) {
        eye.style.left = `${dotCx * scale - glyph / 2}px`;
        eye.style.top = `${(dotCy - viewY) * scale - glyph / 2}px`;
        eye.style.width = `${glyph}px`;
        eye.style.height = `${glyph}px`;
        const glyphSvg = eye.querySelector("svg");
        if (glyphSvg) {
          glyphSvg.setAttribute("width", String(glyph));
          glyphSvg.setAttribute("height", String(glyph));
          glyphSvg.style.animation = "none";
          glyphSvg.style.opacity = "1";
        }
      }
      const bg = value === "paper" ? "#f3efe7" : "#131211";
      const ink = value === "paper" ? "#1b1a17" : "#ece7dc";
      const overlay = document.createElement("div");
      overlay.id = "wordmark-export";
      overlay.style.cssText = `position:fixed;inset:0;z-index:99999;display:flex;align-items:center;justify-content:center;background:${bg};color:${ink};`;
      const pad = document.createElement("div");
      pad.id = "wordmark-crop";
      pad.style.cssText = `display:inline-block;padding:28px 32px;background:${bg};color:${ink};`;
      pad.appendChild(clone);
      overlay.appendChild(pad);
      document.body.appendChild(overlay);
    }, theme);
    shots.push(await page.locator("#wordmark-crop").screenshot());
    await browser.close();
  }
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1800, height: 1400 }, deviceScaleFactor: 1 });
  const paper = shots[0].toString("base64");
  const night = shots[1].toString("base64");
  await page.setContent(`<!doctype html>
    <html>
      <body style="margin:0;display:inline-flex;flex-direction:column">
        <img src="data:image/png;base64,${paper}" />
        <img src="data:image/png;base64,${night}" />
      </body>
    </html>`);
  await mkdir(docs, { recursive: true });
  await page.locator("body").screenshot({ path: path.join(docs, "wordmark.png") });
  await browser.close();
}

async function captureWordmarkVariants() {
  const lab = path.join(root, "frontend", "wordmark-lab.html");
  const browser = await chromium.launch();
  const page = await browser.newPage({
    viewport: { width: 1600, height: 900 },
    deviceScaleFactor: 2,
  });
  await page.goto(`file:///${lab.replaceAll("\\", "/")}`, { waitUntil: "load" });
  await page.addStyleTag({
    content: `
      body { width: max-content; }
      section { padding: 28px 32px; }
      .row { gap: 56px; }
      .h22 { height: 56px; }
      .h44 { height: 112px; }
      figcaption { font-size: 16px; }
    `,
  });
  await mkdir(docs, { recursive: true });
  await page.locator("body").screenshot({ path: path.join(docs, "wordmark-variants.png") });
  await browser.close();
}
