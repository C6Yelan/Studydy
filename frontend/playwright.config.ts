/**
 * 設定透過測試啟動器執行的前端瀏覽器測試。
 *
 * 主要內容：啟動器識別、Chromium 與單一工作程序、失敗截圖和追蹤報告。
 * 關係：由 Playwright 讀取，測試位於 e2e，目標網址由啟動器提供。
 * 流程位置：測試啟動器 → Playwright 設定 → 瀏覽器測試與報告。
 */

import { defineConfig, devices } from "@playwright/test";

const harnessId = process.env.STUDYDY_E2E_HARNESS_ID ?? "";

// 測試啟動器專用的環境變數只供測試設定使用，從瀏覽器程序的環境移除。
const browserEnvironment: Record<string, string> = {};
for (const [name, value] of Object.entries(process.env)) {
  if (value !== undefined && !name.startsWith("STUDYDY_E2E_")) {
    browserEnvironment[name] = value;
  }
}

if (!/^studydy-e2e-[0-9a-f]{32}$/.test(harnessId)) throw new Error("E2E_HARNESS_REQUIRED");

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  forbidOnly: true,
  retries: 0,
  workers: 1,
  timeout: 30_000,
  expect: { timeout: 10_000 },
  outputDir: "test-results",
  reporter: [["line"], ["html", { outputFolder: "playwright-report", open: "never" }]],
  use: {
    baseURL: process.env.STUDYDY_E2E_BASE_URL ?? "http://127.0.0.1:4390",
    headless: true,
    launchOptions: { env: browserEnvironment },
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"], browserName: "chromium" },
    },
  ],
});
