/**
 * 驗證未知網址與無法讀取教材的頁面。
 *
 * 涵蓋情境：不同尺寸的找不到頁面，以及不存在或屬於其他帳號的教材。
 * 測試環境：以 mock API 回應驅動前端。
 */

import { expect, test } from "@playwright/test";
import { json, mockKnowledgeMapApi, sessionId, structureView } from "../../fixtures/knowledge-map";

// 全站體驗檢查的回歸：找不到頁與無法存取的教材。

const otherMaterial = "99999999-9999-4999-8999-999999999999";

for (const width of [1440, 390]) {
  test(`unknown address shows the not-found page instead of silently opening home (${width})`, async ({ page }) => {
    await mockKnowledgeMapApi(page, structureView());
    await page.setViewportSize({ width, height: 844 });
    await page.goto("/foo-bar");
    await expect(page.getByRole("heading", { name: "這座島不在地圖上", level: 1 })).toBeVisible();
    await expect(page).toHaveURL(/\/foo-bar$/);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    await page.getByRole("button", { name: "回到首頁", exact: true }).click();
    await expect(page).toHaveURL(/\/$/);
  });
}

test("missing or foreign material shows a not-found page without delete or confirmation steps", async ({ page }) => {
  await mockKnowledgeMapApi(page, structureView());
  await page.route((url) => url.pathname.startsWith(`/v1/materials/${otherMaterial}`), (route) => json(route, {
    schema: "api-error/v1", request_id: sessionId, reason_code: "RESOURCE_NOT_FOUND", retryable: false, message: "Request could not be completed.",
  }, 404));
  for (const path of [`/materials/${otherMaterial}/sources`, `/materials/${otherMaterial}/concept-cards`, `/materials/${otherMaterial}`]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { name: "找不到這份教材", level: 1 })).toBeVisible();
    await expect(page.getByRole("button", { name: "刪除教材" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "重新讀取" })).toHaveCount(0);
    await expect(page.getByText("從教材到知識地圖")).toHaveCount(0);
  }
  await page.getByRole("button", { name: "回到我的群島", exact: true }).click();
  await expect(page).toHaveURL(/\/materials$/);
});
