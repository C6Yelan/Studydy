/**
 * 提供真 API 瀏覽器測試共用的登入與儲存檢查。
 *
 * 主要內容：經登入表單取得工作階段、比對 localStorage 的完整鍵名清單。
 * 關係：供真 API 規格使用。
 */

import { expect, type Page } from "@playwright/test";

export async function loginToApi(page: Page, path = "/", email = "learner_test@example.com") {
  await page.goto(path);
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("密碼", { exact: true }).fill("Synthetic test password 42");
  await page.getByRole("button", { name: "登入", exact: true }).click();
  await expect(page.getByRole("heading", {
    name: "歡迎回來！今天想探索哪座島？", level: 1, exact: true,
  })).toBeVisible();
}

export async function expectOnlyUiHints(page: Page) {
  await expect.poll(() => page.evaluate(() => Object.keys(localStorage).sort())).toEqual(["studydy.session-hint"]);
}
