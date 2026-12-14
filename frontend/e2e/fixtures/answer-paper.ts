/**
 * 提供題組作答及歷史紀錄的共用瀏覽器操作。
 *
 * 主要內容：依順序選答案、確認可交卷、定位作答紀錄側欄。
 * 關係：供 mock 與真 API 測試操作同一套介面，由呼叫端決定 API 模式。
 */

import { expect, type Page } from "@playwright/test";

export async function answerPaper(page: Page, choices: readonly (number | string | RegExp)[]) {
  for (const [index, choice] of choices.entries()) {
    const question = page.getByRole("article", { name: `第 ${index + 1} 題`, exact: true });
    const option = typeof choice === "number"
      ? question.getByRole("radio").nth(choice)
      : question.getByRole("radio", { name: choice });
    await option.check();
    if (index < choices.length - 1) await page.getByRole("button", { name: "下一題", exact: true }).click();
  }
  await expect(page.getByRole("button", { name: "交卷", exact: true })).toBeEnabled();
}

export const answerHistory = (page: Page) =>
  page.getByRole("complementary", { name: "作答紀錄", exact: true });
