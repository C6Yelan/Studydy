/**
 * 提供教材側欄學習小幫手入口的共用檢查。
 *
 * 主要內容：確認不同視窗尺寸下，入口留在教材工作區側欄。
 * 關係：供概念卡和 Podcast 的 mock 測試檢查瀏覽器版面。
 */

import { expect, type Page } from "@playwright/test";

export async function expectChatInMaterialRail(page: Page, width: number) {
  const nav = page.getByRole("navigation", { name: "教材導覽" });
  if (width <= 720) await nav.getByRole("button", { name: "更多", exact: true }).click();
  const chat = page.getByRole("button", { name: "問小幫手", exact: true });
  await expect(chat).toBeVisible();
  const box = (await chat.boundingBox())!;
  const rail = (await nav.boundingBox())!;
  expect(box.x).toBeGreaterThanOrEqual(rail.x - 0.5);
  expect(box.x + box.width).toBeLessThanOrEqual(rail.x + rail.width + 0.5);
  if (width > 720) expect((await page.locator(".rail").boundingBox())!.width).toBe(236);
}
