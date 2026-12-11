/**
 * 驗證教材筆記的讀取、註解與完整筆記生成。
 *
 * 涵蓋情境：保存選取文字的註解、重新開啟來源、按需生成完整筆記。
 * 測試環境：使用隔離的真 API 和測試資料。
 */

import { expect, test, type Page } from "@playwright/test";
import { loginToApi } from "../../fixtures/api-login";
test.skip(process.env.STUDYDY_E2E_NOTES !== "true", "Requires isolated notes API/DB fixture");
const data = JSON.parse(process.env.STUDYDY_E2E_NOTES_DATA ?? "{}");
// 看過的筆記種類都保持掛著，只以 hidden 隱藏；操作一律限定在目前顯示的那一種。
const shownNotes = (page: Page) => page.locator(".note-kind-panel:not([hidden])");
async function selectText(page: Page) {
  const text = shownNotes(page).locator(".note-paragraph :is(h2, h3, h4, h5) [data-note-text]").first();
  await expect(text).toBeVisible();
  await text.evaluate(element => {
    const range = document.createRange(); range.selectNodeContents(element);
    const selection = window.getSelection()!; selection.removeAllRanges(); selection.addRange(range);
    element.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
  });
}

async function saveComment(page: Page, comment: string) {
  await page.getByRole("button", { name: "寫註記", exact: true }).first().click();
  await page.getByRole("textbox", { name: "個人註記", exact: true }).fill(comment);
  await page.getByRole("button", { name: "儲存註記", exact: true }).click();
  await expect(page.getByRole("dialog")).toBeHidden();
}

test("real notes save an annotation, reopen its source and generate full notes only on demand", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", e => errors.push(e.message));
  await page.setViewportSize({ width: 1440, height: 900 });
  await loginToApi(page);
  await expect(page.locator(".dashboard-content")).toBeVisible();
  await page.goto(`/materials/${data.material}/notes`);
  await expect(page.locator(".note-paragraph")).toHaveCount(3);
  await selectText(page);
  await page.getByRole("button", { name: "標記黃色", exact: true }).click();
  await expect(page.locator(".note-mark-yellow")).toBeVisible();
  await saveComment(page, "真 API 保存我的複習想法");
  await page.reload();
  const badgeNotice = page.getByRole("status", { name: "獲得新徽章" });
  await expect(badgeNotice).toContainText("寫下心得");
  await badgeNotice.getByRole("button", { name: "關閉", exact: true }).click();
  await expect(badgeNotice).toBeHidden();
  await expect(page.getByText("真 API 保存我的複習想法", { exact: true })).toBeVisible();
  await expect(page.locator(".note-mark-yellow")).toBeVisible();
  const controls = page.getByRole("menu", { name: "匯出筆記" });
  for (const format of ["md", "pdf", "docx"]) {
    await page.getByRole("button", { name: "匯出筆記", exact: true }).click();
    const download = page.waitForEvent("download");
    await controls.getByRole("menuitem", { name: ({ md: "Markdown", pdf: "PDF", docx: "Word（.docx）" })[format], exact: true }).click();
    const file = await download;
    expect(file.suggestedFilename()).toBe(`Synthetic-複習速覽.${format}`);
    expect(await file.failure()).toBeNull();
  }
  await page.locator(".note-sources button").first().click();
  await expect(page.getByRole("dialog", { name: "教材來源" })).toBeVisible();
  await expect(page.getByRole("link", { name: "開啟 PDF 來源頁" })).toHaveAttribute("href", /page=1/);
  await page.getByRole("dialog", { name: "教材來源" }).getByRole("button", { name: "關閉", exact: true }).click();
  await page.getByRole("button", { name: "完整筆記", exact: true }).click();
  await expect(page.getByRole("button", { name: "生成完整筆記", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "生成完整筆記", exact: true }).click();
  await expect(shownNotes(page).locator(".note-paragraph")).toHaveCount(3);
  await selectText(page);
  await saveComment(page, "完整筆記的複習想法");
  await page.reload();
  await page.getByRole("button", { name: "完整筆記", exact: true }).click();
  await expect(page.getByText("完整筆記的複習想法", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "複習速覽", exact: true }).click();
  await expect(page.getByText("真 API 保存我的複習想法", { exact: true })).toBeVisible();
  expect(errors).toEqual([]);
});
