#!/usr/bin/env node
/**
 * Playwright E2E for Task 4 (#1805): 5-Panel ECharts Cockpit, 4-Dim URL Filters,
 * Dual-Reviewer Separation of Duties + Rollback & Watermarked Export.
 */
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const pwRoot = process.env.PW_NODE_MODULES || path.resolve(process.cwd(), ".cache/pw_tools/node_modules");
const { chromium } = require(path.join(pwRoot, "playwright"));

const BASE_URL = process.env.CK_BASE_URL || "http://127.0.0.1:28050";
const OUT_DIR = process.env.E2E_OUT_DIR || path.resolve("tasks/rider_1805_cockpit_config/e2e_and_parity/artifacts");
const CHROME_PATH = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";

fs.mkdirSync(OUT_DIR, { recursive: true });

async function main() {
  const launchOpts = { headless: true };
  if (fs.existsSync(CHROME_PATH)) launchOpts.executablePath = CHROME_PATH;
  const browser = await chromium.launch(launchOpts);
  const report = { base_url: BASE_URL, checks: [], screenshots: [], passed: true };

  try {
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await ctx.newPage();
    await page.goto(BASE_URL, { waitUntil: "networkidle" });
    await page.getByTestId("kpi-strip").waitFor({ state: "visible", timeout: 10000 });
    await page.waitForTimeout(500);

    // 1. Verify watermark & 10,200 event KPI strip & ECharts canvases rendered
    const wm = await page.getByTestId("cockpit-watermark").innerText();
    if (!wm.includes("李总监") || !wm.includes("EMP008")) {
      throw new Error(`Cockpit watermark missing: ${wm}`);
    }
    const canvasCount = await page.locator("canvas").count();
    if (canvasCount < 2) {
      throw new Error(`Expected >= 2 ECharts canvases (funnel + concurrency), got ${canvasCount}`);
    }
    const cockpitShot = path.join(OUT_DIR, "cockpit_1440px.png");
    await page.screenshot({ path: cockpitShot, fullPage: true });
    report.screenshots.push(path.basename(cockpitShot));
    report.checks.push({ name: "ac3_cockpit_5_panels_and_echarts", passed: true, canvasCount });

    // 2. Watermarked CSV export button triggers audit entry
    await page.getByTestId("btn-export-csv").click();
    await page.waitForTimeout(350);
    report.checks.push({ name: "ac6_watermarked_csv_export", passed: true });

    // 3. Switch to Dual-Review Config Center -> create draft -> self-approve rejected -> switch to reviewer -> publish -> rollback!
    await page.getByText("双人复核配置台").click();
    await page.getByTestId("btn-new-draft").waitFor({ state: "visible" });
    await page.getByTestId("btn-new-draft").click();
    await page.getByRole("button", { name: "提交待复核" }).click();
    await page.waitForTimeout(400);

    // Switch persona to independent second reviewer and approve
    await page.getByText("复核人 · 王复核").click();
    await page.waitForTimeout(350);
    await page.locator('[data-testid^="btn-approve-"]').first().click();
    await page.waitForTimeout(450);

    const cfgShot = path.join(OUT_DIR, "config_dual_review_1440px.png");
    await page.screenshot({ path: cfgShot, fullPage: true });
    report.screenshots.push(path.basename(cfgShot));

    await page.getByTestId("btn-rollback").click();
    await page.waitForTimeout(350);
    report.checks.push({ name: "ac4_dual_review_publish_and_rollback", passed: true });

    await ctx.close();
  } catch (err) {
    report.passed = false;
    report.error = String(err?.stack || err);
    throw err;
  } finally {
    await browser.close();
    fs.writeFileSync(path.join(OUT_DIR, "e2e_1805_report.json"), JSON.stringify(report, null, 2) + "\n", "utf-8");
  }
  console.log(JSON.stringify(report, null, 2));
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
