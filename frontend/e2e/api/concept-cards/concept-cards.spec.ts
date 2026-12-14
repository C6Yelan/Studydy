/**
 * 驗證概念卡卡組的保存與來源回查。
 *
 * 涵蓋情境：選取概念建立卡組、重新登入後開啟卡組、從卡片回查原始教材。
 * 測試環境：使用隔離的真 API 和測試資料。
 */

import { expect, test } from "@playwright/test";
import { expectOnlyUiHints, loginToApi } from "../../fixtures/api-login";

test.skip(process.env.STUDYDY_E2E_CARDS !== "true", "Requires isolated card API/DB fixture");

test("real API persists selected cards across fresh login and resolves original evidence", async ({ browser }) => {
  const first = await browser.newContext();
  const page = await first.newPage();
  await loginToApi(page, "/login");
  await page.getByRole("navigation", { name: "主要導覽" }).getByRole("link", { name: /^翻卡片/ }).click();
  await page.getByRole("button", { name: "建立卡組", exact: true }).click();
  await expect(page).toHaveURL(/\/concept-cards\/new$/);
  // 選擇教材是島嶼卡片清單，點選後進入該教材的建立卡組頁。
  await page.getByRole("group", { name: "選擇教材", exact: true }).getByRole("button", { name: /^Synthetic\.pdf/ }).click();
  await expect(page).toHaveURL(/\/create-cards$/);
  await page.getByLabel("卡組名稱", { exact: true }).fill("隔離測試卡組");
  await page.getByRole("button", { name: "建立並開始翻卡" }).click();
  await expect(page).toHaveURL(/\/concept-cards\/[0-9a-f-]+$/);
  await page.locator(".card-practice-front").click();
  await expect(page.locator(".visual-concept-card")).toHaveAttribute("title", "Stack｜概念卡");
  await expect(page.locator(".visual-concept-card")).toBeVisible();
  const savedPath = new URL(page.url()).pathname;
  await page.locator(".card-page-ref").click();
  await expect(page.locator(".flashcard-point")).toContainText("LIFO");
  await page.getByRole("button", { name: "Synthetic.pdf · 第 1 頁", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "教材來源" });
  await expect(dialog).toBeVisible();
  const href = await dialog.getByRole("link", { name: "開啟 PDF 來源頁" }).getAttribute("href");
  const source = await first.request.get(href!.split("#")[0]);
  expect(source.status()).toBe(200);
  expect((await source.body()).subarray(0, 4).toString()).toBe("%PDF");
  await page.keyboard.press("Escape");
  await page.goto("/profile");
  await page.getByRole("button", { name: "登出", exact: true }).click();
  await expect(page.getByRole("heading", { name: "登入你的帳戶" })).toBeVisible();
  await first.close();
  const second = await browser.newContext();
  const reopened = await second.newPage();
  await loginToApi(reopened, "/login");
  await reopened.getByRole("navigation", { name: "主要導覽" }).getByRole("link", { name: /^翻卡片/ }).click();
  await reopened.getByRole("button", { name: "開始翻卡", exact: true }).click();
  await expect(reopened).toHaveURL(new RegExp(`${savedPath}$`));
  await reopened.locator(".card-practice-front").click();
  await expect(reopened.locator(".visual-concept-card")).toHaveAttribute("title", "Stack｜概念卡");
  await reopened.getByRole("button", { name: "回到翻卡片", exact: true }).click();
  await reopened.getByRole("button", { name: "調整卡組「隔離測試卡組」" }).click();
  await reopened.locator(".material-management-menu[open]").getByRole("button", { name: "調整卡組", exact: true }).click();
  await reopened.getByLabel("卡組名稱", { exact: true }).fill("隔離測試卡組已編輯");
  await reopened.getByRole("button", { name: "保存變更", exact: true }).click();
  await expect(reopened).toHaveURL(new RegExp(`${savedPath}$`));
  await reopened.reload();
  await expect(reopened.getByRole("heading", { name: "隔離測試卡組已編輯", exact: true })).toBeVisible();
  await reopened.getByRole('navigation', { name: '教材導覽' }).getByRole('link', { name: '翻卡片', exact: true }).click();
  await reopened.getByRole("button", { name: "調整卡組「隔離測試卡組已編輯」" }).click();
  await reopened.getByRole("button", { name: "刪除卡組「隔離測試卡組已編輯」" }).click();
  await expect(reopened.getByRole("dialog")).toHaveCount(0);
  await expect(reopened.getByRole("group", { name: "刪除卡組確認" })).toBeVisible();
  await reopened.getByRole("button", { name: "確認刪除卡組" }).click();
  // 刪除最後一個卡組後回到空卡組引導。
  await expect(reopened.getByRole("region", { name: "空卡組引導" })).toBeVisible();
  await expectOnlyUiHints(reopened);
  const library = await (await second.request.get("/v1/materials")).json();
  expect(library.materials).toHaveLength(1);
  expect(library.materials[0].study_sessions).toEqual([]);
  await second.close();
});
