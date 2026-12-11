/**
 * 驗證學習工作區的作答紀錄側欄。
 *
 * 涵蓋情境：已有結果時切換紀錄，空紀錄時讓內容使用完整寬度。
 * 測試環境：以 mock API 回應驅動前端。
 */

import { answerHistory } from "../../fixtures/answer-paper";
import { expect, test } from "@playwright/test";
import { studyLayoutFixture } from "../../fixtures/study-layout.mjs";

for (const width of [1440, 390]) {
  test(`result history navigation at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    const fixture = await studyLayoutFixture(page, "completed", { kind: "remediation", wrong: [], navigation: true }); await fixture.open();
    const history = answerHistory(page);
    await expect(history).toBeVisible();
    await history.locator("li button").last().click();
    await expect(page.locator(".assessment-cycle")).toBeVisible();
    await expect(page.locator(".feedback-card").first()).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
  test(`empty history keeps full content width at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    const fixture = await studyLayoutFixture(page, "preparation", { noHistory: true }); await fixture.open();
    const workspace = (await page.locator(".study-workspace").boundingBox())!;
    expect((await page.locator(".study-main").boundingBox())!.width).toBeCloseTo(workspace.width, 0);
    await expect(page.getByRole("button", { name: "開始學習", exact: true })).toBeVisible();
  });
}
