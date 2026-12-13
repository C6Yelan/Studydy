/**
 * 驗證概念卡的建立、管理、閱讀與複習。
 *
 * 涵蓋情境：概念選取與卡組保存、版本及帳號隔離、Canvas 繪製和 PNG 匯出、卡片分批讀取與補強。
 * 測試環境：攔截 API 回應；繪圖與 PNG 匯出仍由瀏覽器執行。
 */

import { cardDrawing } from "../../fixtures/canvas-cards";
import { difficultyView } from "../../fixtures/learning-diagnosis";
import type { CardGeneration } from "../../../src/api/contracts";
import { expect, test, type Page } from "@playwright/test";
import { artifactId, materialId, sessionId, structureRevision, structureView, json } from "../../fixtures/knowledge-map";
import { cardSetId, mapPath, showCardBack, openSources, sourceDesign, mockCards } from "./card-mocks";

test("card difficulty stays bound to the saved card revision", async ({ page }) => {
  const fixture = await mockCards(page, { saved: true });
  fixture.material.head_revision = `knowledge-structure:sha256:${"9".repeat(64)}`;
  fixture.material.available_structures.push({ ...fixture.material.available_structures[0],
    run_id: "66666666-6666-4666-8666-666666666666", knowledge_structure_revision: fixture.material.head_revision });
  const requests: string[] = [];
  await page.route("**/concept-difficulty", route => {
    requests.push(decodeURIComponent(new URL(route.request().url()).pathname));
    return json(route, { ...difficultyView(materialId, structureRevision), concepts: [{
      concept_id: structureView().concepts[0].concept_id, label: "堆疊（Stack）", level: "hard", reason: "需先學 3 層先備概念。",
      personal_difficulty: true, incorrect_count: 2, answer_count: 3,
    }] });
  });
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await showCardBack(page);
  await expect(page.locator(".card-face-badge .concept-difficulty")).toContainText("預估偏難");
  await expect(page.locator(".card-face-badge .concept-difficulty")).toContainText("你的難點");
  await openSources(page);
  const detail = page.locator(".card-source-drawer .concept-difficulty");
  await expect(detail).toContainText("需先學 3 層先備概念。");
  await expect(detail).toContainText("答錯率 67%（2 / 3 題）");
  expect(requests).toEqual([`/v1/materials/${materialId}/knowledge-structures/${structureRevision}/concept-difficulty`]);
  await page.reload();
  await showCardBack(page);
  await expect(page.locator(".card-face-badge .concept-difficulty")).toContainText("你的難點");
  await openSources(page);
  await expect(page.locator(".card-source-drawer .concept-difficulty")).toContainText("答錯率 67%（2 / 3 題）");
});

async function openSavedCardManagement(page: Page) {
  await expect(page.getByRole("button", { name: "調整卡組", exact: true })).toHaveCount(0);
  await page.getByRole('navigation', { name: '教材導覽' }).getByRole('link', { name: '翻卡片', exact: true }).click();
  await page.locator(".library-item .material-management-menu summary").click();
  await page.locator(".material-management-menu[open]").getByRole("button", { name: "調整卡組", exact: true }).click();
}

test("card creation fits a desktop viewport and preserves selections across pages and search", async ({ page }) => {
  const fixture = await mockCards(page, { many: true, long: true, withProgress: true });
  let progressReads = 0;
  page.on("request", request => { if (new URL(request.url()).pathname.endsWith("/map-progress")) progressReads++; });
  await page.setViewportSize({ width: 1366, height: 768 });
  await page.goto(mapPath + "/create-cards");
  const manual = page.getByRole("region", { name: "選擇概念", exact: true });
  const pagination = page.getByRole("navigation", { name: "概念清單分頁" });
  for (const viewport of [{ width: 1440, height: 900 }, { width: 1366, height: 768 }, { width: 1280, height: 720 }, { width: 1024, height: 768 }]) {
    await page.setViewportSize(viewport);
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollHeight <= innerHeight && document.documentElement.scrollWidth === innerWidth)).toBe(true);
    await expect.poll(() => manual.getByRole("checkbox").count()).toBeGreaterThanOrEqual(viewport.height > 850 ? 12 : 9);
    const firstRow = await manual.locator(".card-picker-option").evaluateAll(elements => elements.slice(0, 3).map(element => {
      const { x, y } = element.getBoundingClientRect();
      return { x, y };
    }));
    expect(firstRow[0].y).toBe(firstRow[1].y);
    expect(firstRow[1].y).toBe(firstRow[2].y);
    expect(firstRow[0].x).toBeLessThan(firstRow[1].x);
    expect(firstRow[1].x).toBeLessThan(firstRow[2].x);
  }
  await page.setViewportSize({ width: 1366, height: 768 });
  await expect.poll(() => manual.getByRole("checkbox").count()).toBeGreaterThanOrEqual(9);
  await manual.getByRole("button", { name: "取消全選", exact: true }).click();
  const nextPageConcept = fixture.view.concepts[await manual.getByRole("checkbox").count()].concept_id;
  await manual.getByRole("checkbox").first().check();
  await pagination.getByRole("button", { name: "下一頁", exact: true }).click();
  await manual.getByRole("checkbox").first().check();
  await pagination.getByRole("button", { name: "上一頁", exact: true }).click();
  await expect(manual.getByRole("checkbox").first()).toBeChecked();
  await manual.getByRole("searchbox", { name: "搜尋概念" }).fill("概念 31");
  await expect(manual.getByRole("checkbox")).toHaveCount(1);
  await manual.getByRole("checkbox").check();
  await manual.getByRole("searchbox", { name: "搜尋概念" }).fill("");
  await manual.getByRole("button", { name: "預覽「堆疊（Stack）」" }).click();
  await expect(page.getByRole("region", { name: "這個概念的重點" })).toContainText("最後一個條件不可遺漏");
  await expect(manual).toContainText('已選 3');
  const onlySelected = manual.getByRole("button", { name: "已選 3", exact:true });
  await onlySelected.click();
  await expect(onlySelected).toHaveAttribute("aria-pressed", "true");
  await expect(manual.getByRole("checkbox")).toHaveCount(3);
  const unselected = manual.getByRole("button", {name:"未選 28", exact:true});
  await unselected.click();
  await expect(manual.getByRole("checkbox").first()).not.toBeChecked();
  await manual.getByRole("button", {name:"全部 31", exact:true}).press("Space");
  await expect(onlySelected).toHaveAttribute("aria-pressed", "false");
  await expect(manual.getByRole("checkbox").first()).toBeChecked();

  await expect.poll(() => page.evaluate(() => document.documentElement.scrollHeight <= innerHeight)).toBe(true);
  await pagination.getByRole("button", { name: "下一頁", exact: true }).click();
  await page.getByRole("button", { name: "建立並開始翻卡" }).click();
  await expect(page).toHaveURL(new RegExp(`/concept-cards/${cardSetId}$`));
  expect(fixture.requests).toHaveLength(1);
  expect((fixture.requests[0].body as { concept_ids: string[] }).concept_ids).toEqual([fixture.view.concepts[0].concept_id, nextPageConcept, fixture.view.concepts[30].concept_id]);
  expect(progressReads).toBe(0);
  expect(fixture.forbiddenMutations).toEqual([]);
});

test("map creates a saved multi-card deck; keyboard, sources and shuffle work", async ({ page }) => {
  const fixture = await mockCards(page);
  await page.goto(mapPath);
  await page.getByRole("navigation", { name: "教材導覽" }).getByRole("link", { name: "翻卡片", exact: true }).click();
  await page.locator(".library-header").getByRole("button", { name: "建立卡組", exact: true }).click();
  await expect(page.getByRole("heading", { name: "建立卡組" })).toBeVisible();
  const name = page.getByLabel("卡組名稱", { exact: true });
  await name.fill("字".repeat(41));
  await expect(name).toHaveValue("字".repeat(40));
  await name.fill("我的資料結構卡組");
  await page.getByRole("button", { name: "取消全選", exact: true }).click();
  await expect(page.getByRole("button", { name: "建立並開始翻卡" })).toBeDisabled();
  await page.getByRole("button", { name: "全選", exact: true }).click();
  await page.screenshot({ path: "../.studydy-runtime/card-preview/create-desktop.png", fullPage: true });
  await page.getByRole("button", { name: "建立並開始翻卡" }).click();
  await expect(page).toHaveURL(new RegExp(`/concept-cards/${cardSetId}$`));
  expect(fixture.requests).toHaveLength(1);
  await expect(page.locator(".card-practice-front")).toContainText("堆疊（Stack）");
  await page.locator(".cards-study-stage").focus();
  await page.screenshot({ path: "../.studydy-runtime/card-preview/study-front-desktop.png", fullPage: true });
  await showCardBack(page);
  await expect(page.locator(".visual-concept-card")).toBeVisible();
  await expect(page.locator(".card-source-drawer")).toHaveCount(0);
  await showCardBack(page);
  await openSources(page);
  await expect(page.locator(".flashcard-point")).toContainText("後進先出");
  await expect(page.locator(".flashcard")).not.toContainText("先備");
  await expect(page.getByRole("region", { name: "概念重點來源", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Synthetic.pdf · 第 1 頁" })).toBeVisible();
  await page.getByRole("button", { name: "Synthetic.pdf · 第 1 頁" }).click();
  await expect(page.getByRole("dialog", { name: "教材來源" })).toBeVisible();
  await expect(page.getByRole("link", { name: "開啟 PDF 來源頁" })).toHaveAttribute("href", `/v1/artifacts/${artifactId}#page=1`);
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "下一張", exact: true }).click();
  await showCardBack(page);
  await expect(page.locator(".visual-concept-card")).toHaveAttribute("title", "陣列（Array）｜概念卡");
  await page.keyboard.press("ArrowLeft");
  await showCardBack(page);
  await expect(page.locator(".visual-concept-card")).toHaveAttribute("title", "堆疊（Stack）｜概念卡");
  await showCardBack(page);
  await openSources(page);
  await page.screenshot({ path: "../.studydy-runtime/card-preview/study-details-desktop.png", fullPage: true });
  await page.getByRole("button", { name: "洗牌重看" }).click();
  await expect(page.locator(".cards-study-notice")).toHaveText("已洗牌，從第一張開始。");
  await page.getByRole("button", { name: "下一張", exact: true }).click();
  await page.getByRole("button", { name: "完成本輪" }).click();
  await expect(page.getByRole("heading", { name: "已瀏覽全部卡片" })).toBeVisible();
  await page.getByRole("button", { name: "再看一次" }).click();
  await page.reload();
  await showCardBack(page);
  await expect(page.locator(".visual-concept-card")).toHaveAttribute("title", "堆疊（Stack）｜概念卡");
  await page.getByRole('navigation', { name: '教材導覽' }).getByRole('link', { name: '翻卡片', exact: true }).click();
  await expect(page.getByRole("heading", { name: "我的資料結構卡組" })).toBeVisible();
  await page.screenshot({ path: "../.studydy-runtime/card-preview/library-desktop.png", fullPage: true });
  expect(fixture.forbiddenMutations).toEqual([]);
});

test("card deletion confirms inline, cancels safely and retries once", async ({ page }) => {
  const title = "資料結構考前複習｜堆疊、陣列與佇列的核心概念";
  const fixture = await mockCards(page, { saved: true, title });
  let deletes = 0;
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route(`**/v1/card-sets/${cardSetId}`, async route => {
    if (route.request().method() !== "DELETE") return route.fallback();
    deletes++;
    if (deletes === 1) return json(route, { schema: "api-error/v1", request_id: sessionId, reason_code: "STORAGE_UNAVAILABLE", retryable: true, message: "Request could not be completed." }, 503);
    await pending;
    return route.fallback();
  });
  await page.goto("/concept-cards");
  const card = page.getByRole("article", { name: title, exact: true });
  const opener = card.getByRole("button", { name: `調整卡組「${title}」`, exact: true });
  const confirmation = card.getByRole("group", { name: "刪除卡組確認" });
  for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(viewport);
    await opener.click();
    await card.getByRole("button", { name: `刪除卡組「${title}」`, exact: true }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(confirmation.getByText("確定刪除？", { exact: true })).toBeVisible();
    await expect(confirmation.getByText(title, { exact: true })).toHaveCount(0);
    await expect(confirmation.getByRole("button", { name: "取消", exact: true })).toBeFocused();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(viewport.width);
    await page.keyboard.press("Escape");
    await expect(confirmation).toHaveCount(0);
    await expect(opener).toBeFocused();
    await opener.click();
    await card.getByRole("button", { name: `刪除卡組「${title}」`, exact: true }).click();
    await confirmation.getByRole("button", { name: "取消", exact: true }).click();
    await expect(opener).toBeFocused();
    expect(deletes).toBe(0);
  }
  await opener.click();
  await card.getByRole("button", { name: `刪除卡組「${title}」`, exact: true }).click();
  await confirmation.getByRole("button", { name: "確認刪除卡組", exact: true }).click();
  await expect(confirmation.getByRole("alert")).toContainText("無法刪除卡組。資料服務暫時無法使用");
  await expect(confirmation.getByRole("button", { name: "取消", exact: true })).toBeFocused();
  await expect(card).toBeVisible();
  expect(deletes).toBe(1);
  // 連按兩次確認（同一個事件迴圈內）只送出一次刪除。
  await confirmation.getByRole("button", { name: "確認刪除卡組", exact: true }).evaluate(button => {
    (button as HTMLButtonElement).click();
    (button as HTMLButtonElement).click();
  });
  await expect.poll(() => deletes).toBe(2);
  await expect(confirmation.getByRole("button", { name: "正在刪除…", exact: true })).toBeDisabled();
  await expect(confirmation.getByRole("button", { name: "取消", exact: true })).toBeDisabled();
  await page.keyboard.press("Escape");
  await expect(confirmation).toBeVisible();
  release();
  // 數量在標題下方的說明行；刪除後焦點回到頁面標題。
  await expect(page.locator(".library-subtitle b")).toHaveText("0 組卡片");
  await expect(page.getByRole("heading", { level: 1, name: "翻卡片" })).toBeFocused();
  await expect(card).toHaveCount(0);
  await expect(page.getByRole("region", { name: "空卡組引導" })).toBeVisible();
  expect(deletes).toBe(2);
  expect(fixture.forbiddenMutations).toEqual([]);
});

test("a late list read cannot restore a deleted card while another card is renamed", async ({ page }) => {
  const fixture = await mockCards(page, { saved: true });
  const otherId = "88888888-8888-4888-8888-888888888888";
  let items = [fixture.summary(), { ...fixture.summary(), card_set_id: otherId, name: "另一個卡組" }];
  let reads = 0;
  let releaseRead!: () => void;
  let releaseDelete!: () => void;
  const pendingRead = new Promise<void>(resolve => { releaseRead = resolve; });
  const pendingDelete = new Promise<void>(resolve => { releaseDelete = resolve; });
  await page.route("**/v1/card-sets", async route => {
    reads++;
    const snapshot = structuredClone(items);
    if (reads === 2) await pendingRead;
    return json(route, { schema: "card-set-list/v1", card_sets: snapshot });
  });
  await page.route(`**/v1/card-sets/${cardSetId}`, async route => {
    if (route.request().method() !== "DELETE") return route.fallback();
    await pendingDelete;
    items = items.filter(item => item.card_set_id !== cardSetId);
    return route.fallback();
  });
  await page.route(`**/v1/card-sets/${otherId}/update`, route => {
    const body = route.request().postDataJSON();
    items = items.map(item => item.card_set_id === otherId ? { ...item, name: body.name, version: item.version + 1 } : item);
    return json(route, items.find(item => item.card_set_id === otherId));
  });
  await page.goto("/concept-cards");
  const target = page.getByRole("article", { name: "資料結構 · 核心概念", exact: true });
  await target.getByRole("button", { name: "調整卡組「資料結構 · 核心概念」" }).click();
  await target.getByRole("button", { name: "刪除卡組「資料結構 · 核心概念」" }).click();
  await target.getByRole("button", { name: "確認刪除卡組" }).click();
  const other = page.getByRole("article", { name: "另一個卡組", exact: true });
  await other.getByRole("button", { name: "調整卡組「另一個卡組」" }).click();
  await other.getByRole("button", { name: "重新命名", exact: true }).click();
  await other.getByLabel("卡組名稱").fill("已重新命名的卡組");
  await other.getByRole("button", { name: "儲存", exact: true }).click();
  await expect.poll(() => reads).toBe(2);
  const heading = page.getByRole("heading", { level: 1, name: "翻卡片" });
  await heading.focus();
  releaseDelete();
  await expect(target).toHaveCount(0);
  await expect(page.getByRole("article", { name: "已重新命名的卡組", exact: true })).toBeVisible();
  await expect(heading).toBeFocused();
  const lateRead = page.waitForResponse(response => response.url().endsWith("/v1/card-sets"));
  releaseRead();
  await lateRead;
  await expect(page.locator(".library-item")).toHaveCount(1);
  await expect(target).toHaveCount(0);
  await expect(page.locator(".library-subtitle b")).toHaveText("1 組卡片");
});

test("account collection can select a material; failed save retries the same intent", async ({ page }) => {
  const fixture = await mockCards(page);
  await page.goto("/concept-cards");
  await page.getByRole("button", { name: "建立卡組", exact: true }).click();
  await expect(page).toHaveURL(/\/concept-cards\/new$/);
  await page.getByRole("group", { name: "選擇教材" }).getByRole("button", { name: /資料結構講義\.pdf/ }).click();
  await expect(page.getByRole("heading", { name: "建立卡組" })).toBeVisible();
  const keys: string[] = [];
  let fail = true;
  await page.route(`**/v1/materials/${materialId}/card-sets`, async (route) => {
    keys.push(route.request().headers()["idempotency-key"]);
    if (fail) {
      fail = false;
      return json(route, { schema: "api-error/v1", request_id: sessionId, reason_code: "STORAGE_UNAVAILABLE", retryable: true, message: "Request could not be completed." }, 503);
    }
    return route.fallback();
  });
  await page.getByRole("button", { name: "建立並開始翻卡" }).click();
  await expect(page.getByRole("alert")).toContainText("資料服務暫時無法使用");
  await page.getByRole("button", { name: "建立並開始翻卡" }).click();
  await showCardBack(page);
  await expect(page.locator(".visual-concept-card")).toBeVisible();
  expect(keys).toHaveLength(2);
  expect(keys[0]).toBe(keys[1]);
  expect(fixture.requests).toHaveLength(1);
});

test("saved decks can be renamed and edited without replacing their identity", async ({ page }) => {
  await mockCards(page, { saved: true });
  await page.goto("/concept-cards");
  await page.getByRole("button", { name: "調整卡組「資料結構 · 核心概念」" }).click();
  await expect(page.getByRole("button", { name: "重新命名", exact: true })).toHaveCount(1);
  await page.locator(".material-management-menu[open]").getByRole("button", { name: "調整卡組", exact: true }).click();
  await page.getByLabel("卡組名稱", { exact: true }).fill("字".repeat(41));
  await expect(page.getByLabel("卡組名稱", { exact: true })).toHaveValue("字".repeat(40));
  await page.getByLabel("卡組名稱", { exact: true }).fill("重新命名的卡組");
  await page.getByRole("button", { name: "保存變更", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/concept-cards/${cardSetId}$`));
  await expect(page.getByRole("heading", { name: "重新命名的卡組", exact: true })).toBeVisible();
  await openSavedCardManagement(page);
  await page.getByRole("checkbox").nth(1).uncheck();
  await page.getByRole("button", { name: "保存變更", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/concept-cards/${cardSetId}$`));
  await expect(page.locator(".card-dock-count")).toContainText("1 / 1");
  await openSavedCardManagement(page);
  await expect(page.getByRole("checkbox").nth(1)).not.toBeChecked();
  await page.getByRole("button", { name: "全選", exact: true }).click();
  await page.getByRole("button", { name: "保存變更", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/concept-cards/${cardSetId}$`));
  await page.reload();
  await expect(page.locator(".card-dock-count")).toContainText("1 / 2");
  await openSavedCardManagement(page);
  await page.getByLabel("卡組名稱", { exact: true }).fill("不應保存");
  await page.getByRole("button", { name: "取消變更", exact: true }).click();
  await expect(page.getByRole("heading", { name: "重新命名的卡組", exact: true })).toBeVisible();
});

// 章節分區：兩章，第一章 10 個概念，其餘在第二章。
function chapterRegions(fixture: Awaited<ReturnType<typeof mockCards>>, basis: "chapters" | "source" = "chapters") {
  const ids = fixture.view.concepts.map((concept) => concept.concept_id);
  return { schema: "knowledge-regions/v1", groups: [], partial: false, material_id: materialId, knowledge_structure_revision: fixture.view.knowledge_structure_revision, basis,
    regions: [
      { group_id: null, region_id: "chapter:1", label: "第一章 基本結構", source_id: null, concept_ids: ids.slice(0, 10) },
      { group_id: null, region_id: "chapter:2", label: "第二章 進階操作", source_id: null, concept_ids: ids.slice(10) },
    ] };
}

test("card creation groups concepts by chapter and a chapter checkbox selects the whole chapter", async ({ page }) => {
  const fixture = await mockCards(page, { many: true });
  await page.route(`**/v1/materials/${materialId}/knowledge-structures/*/regions`, (route) => json(route, chapterRegions(fixture)));
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(mapPath + "/create-cards");
  const manual = page.getByRole("region", { name: "選擇概念", exact: true });
  const first = manual.getByRole("checkbox", { name: "整章選取：第一章 基本結構" });
  const second = manual.getByRole("checkbox", { name: "整章選取：第二章 進階操作" });
  await expect(first).toBeVisible();
  // 章節分組不分頁，31 個概念全部在清單裡。
  await expect(manual.getByRole("navigation", { name: "概念清單分頁" })).toHaveCount(0);
  await expect(manual.locator(".card-picker-option")).toHaveCount(31);
  await expect(first).toBeChecked();
  await manual.getByRole("button", { name: "取消全選", exact: true }).click();
  await expect(page.locator(".cards-create-summary strong")).toHaveText("已選 0 個概念");
  // 勾第一章：選到那章全部 10 個概念，第二章不動。
  await first.check();
  await expect(page.locator(".cards-create-summary strong")).toHaveText("已選 10 個概念");
  await expect(manual).toContainText("已選 10");
  await expect(second).not.toBeChecked();
  await manual.getByRole("button", { name: "已選 10", exact: true }).click();
  await expect(manual.locator(".card-picker-option")).toHaveCount(10);
  await manual.getByRole("button", { name: "全部 31", exact: true }).click();
  // 章裡取消一個概念，整章變成半選；再勾整章就補齊。
  await manual.locator(".card-picker-option").first().getByRole("checkbox").uncheck();
  expect(await first.evaluate((box: HTMLInputElement) => box.indeterminate)).toBe(true);
  await expect(page.locator(".cards-create-summary strong")).toHaveText("已選 9 個概念");
  await first.check();
  await expect(page.locator(".cards-create-summary strong")).toHaveText("已選 10 個概念");
  // 搜尋只縮小清單；勾整章仍是選那章全部概念。
  await first.uncheck();
  await manual.getByRole("searchbox", { name: "搜尋概念" }).fill("概念 31");
  await expect(manual.locator(".card-picker-option")).toHaveCount(1);
  await expect(first).toHaveCount(0);
  await manual.getByRole("searchbox", { name: "搜尋概念" }).fill("");
  await second.check();
  await expect(page.locator(".cards-create-summary strong")).toHaveText("已選 21 個概念");
  await page.getByRole("button", { name: "建立並開始翻卡" }).click();
  await expect(page).toHaveURL(new RegExp(`/concept-cards/${cardSetId}$`));
  expect(fixture.requests).toHaveLength(1);
  expect(new Set((fixture.requests[0].body as { concept_ids: string[] }).concept_ids)).toEqual(new Set(fixture.view.concepts.slice(10).map((concept) => concept.concept_id)));
});

test("on phones the create bar stays in view above the tab bar while the long concept list scrolls", async ({ page }) => {
  const fixture = await mockCards(page, { many: true });
  await page.route(`**/v1/materials/${materialId}/knowledge-structures/*/regions`, (route) => json(route, chapterRegions(fixture)));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(mapPath + "/create-cards");
  await expect(page.locator(".card-picker-option")).toHaveCount(31);
  const create = page.getByRole("button", { name: "建立並開始翻卡" });
  const tabs = page.getByRole("navigation", { name: "教材導覽", exact: true });
  const height = await page.evaluate(() => document.documentElement.scrollHeight);
  expect(height).toBeGreaterThan(844 * 2);
  // 清單頂端與中段都不用捲到最後就按得到，而且不被底部頁籤蓋住。
  for (const top of [0, height / 2]) {
    await page.evaluate((y) => window.scrollTo(0, y), top);
    await expect(create).toBeInViewport();
    const button = (await create.boundingBox())!;
    expect(button.y + button.height).toBeLessThanOrEqual((await tabs.boundingBox())!.y);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});

for (const unavailable of ["failed", "source"] as const) {
  test(`card creation falls back to the paged list when regions are ${unavailable === "failed" ? "unreadable" : "grouped by source file"}`, async ({ page }) => {
    const fixture = await mockCards(page, { many: true });
    await page.route(`**/v1/materials/${materialId}/knowledge-structures/*/regions`, (route) =>
      unavailable === "failed" ? route.fulfill({ status: 500, json: { schema: "api-error/v1", request_id: sessionId, reason_code: "INTERNAL_ERROR", retryable: true, message: "Request could not be completed." } })
        : json(route, chapterRegions(fixture, "source")));
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto(mapPath + "/create-cards");
    const manual = page.getByRole("region", { name: "選擇概念", exact: true });
    await expect(manual.getByRole("navigation", { name: "概念清單分頁" })).toBeVisible();
    await expect(manual.getByRole("checkbox", { name: /^整章選取/ })).toHaveCount(0);
    expect(await manual.locator(".card-picker-option").count()).toBeLessThan(31);
  });
}

test("late card save and source read do not reopen a page after navigation", async ({ page }) => {
  await mockCards(page);
  let releaseSave!: () => void;
  const saveGate = new Promise<void>((resolve) => { releaseSave = resolve; });
  await page.route(`**/v1/materials/${materialId}/card-sets`, async (route) => { await saveGate; await route.fallback(); });
  await page.goto(mapPath + "/create-cards");
  const saving = page.waitForRequest((r) => r.url().endsWith("/card-sets") && r.method() === "POST");
  await page.getByRole("button", { name: "建立並開始翻卡" }).click();
  await saving;
  // 教材內沒有全站導覽；用教材頁首的返回鍵離開。
  await page.getByRole("button", { name: "回到翻卡片", exact: true }).click();
  const saved = page.waitForResponse((r) => r.url().endsWith("/card-sets") && r.request().method() === "POST");
  releaseSave();
  await saved;
  await expect(page).toHaveURL(new RegExp(`/materials/${materialId}/concept-cards$`));
  await page.reload();
  await page.getByRole("button", { name: "開始翻卡", exact: true }).click();
  await showCardBack(page);
  await openSources(page);
  let releaseSource!: () => void;
  const sourceGate = new Promise<void>((resolve) => { releaseSource = resolve; });
  await page.route("**/evidence/*/source", async (route) => { await sourceGate; await route.fallback(); });
  const reading = page.waitForRequest("**/evidence/*/source");
  await page.getByRole("button", { name: "Synthetic.pdf · 第 1 頁" }).click();
  await reading;
  await page.getByRole('navigation', { name: '教材導覽' }).getByRole('link', { name: '翻卡片', exact: true }).click();
  const sourceRead = page.waitForResponse("**/evidence/*/source");
  releaseSource();
  await sourceRead;
  await expect(page).toHaveURL(new RegExp(`/materials/${materialId}/concept-cards$`));
  await expect(page.locator('.library-grid')).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("card library renames inline like materials without changing selected cards", async ({ page }) => {
  await mockCards(page, { saved: true });
  await page.goto('/concept-cards');
  await page.getByRole('button', { name: '調整卡組「資料結構 · 核心概念」' }).click();
  await page.getByRole('button', { name: '重新命名', exact: true }).click();
  const form = page.getByRole('form', { name: '重新命名卡組' });
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(form.getByLabel('卡組名稱')).toBeFocused();
  await form.getByLabel('卡組名稱').fill('暫不保存');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('heading', { name: '資料結構 · 核心概念' })).toBeVisible();
  await page.getByRole('button', { name: '調整卡組「資料結構 · 核心概念」' }).click();
  await page.getByRole('button', { name: '重新命名', exact: true }).click();
  await form.getByLabel('卡組名稱').fill('我的新卡組名稱');
  const update = page.waitForRequest(r => r.url().endsWith(`/card-sets/${cardSetId}/update`));
  await form.getByRole('button', { name: '儲存', exact: true }).click();
  expect((await update).postDataJSON()).not.toHaveProperty('concept_ids');
  await expect(page.getByRole('heading', { name: '我的新卡組名稱' })).toBeVisible();
  await expect(page.getByText(/2 張卡片/)).toBeVisible();
});

test("saved card views and editing stay inside the material workspace from either entry", async ({ page }) => {
  await mockCards(page, { saved: true });
  await page.goto('/concept-cards');
  await page.getByRole('button', { name: '開始翻卡', exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/materials/${materialId}/concept-cards/${cardSetId}$`));
  const tabs = page.getByRole('navigation', { name: '教材導覽' });
  await expect(tabs).toBeVisible();
  await expect(tabs.getByRole('link', { name: '翻卡片', exact: true })).toHaveAttribute('aria-current', 'page');
  await openSavedCardManagement(page);
  await expect(page).toHaveURL(new RegExp(`/materials/${materialId}/concept-cards/${cardSetId}/edit$`));
  await expect(tabs).toBeVisible();
  await page.getByRole('button', { name: '取消變更', exact: true }).click();
  await expect(tabs).toBeVisible();
  await page.getByRole('navigation', { name: '教材導覽' }).getByRole('link', { name: '翻卡片', exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/materials/${materialId}/concept-cards$`));
  await expect(tabs).toBeVisible();
  // 從全站概念卡列表開啟調整卡組時保留返回該列表。
  await page.goto('/concept-cards');
  await page.getByRole('button', { name: '調整卡組「資料結構 · 核心概念」' }).click();
  await page.locator('.material-management-menu[open]').getByRole('button', { name: '調整卡組', exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/materials/${materialId}/concept-cards/${cardSetId}/edit$`));
  await page.getByRole('button', { name: '回到翻卡片', exact: true }).click();
  await expect(page).toHaveURL(/\/concept-cards$/);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});

test("selection counts concepts while saved library and study count generated pages", async ({ page }) => {
  const fixture = await mockCards(page, { saved: true });
  const { view } = fixture;
  view.relations = [];
  const concept = view.concepts[0];
  concept.claims = Array.from({ length: 7 }, (_, i) => ({ ...structuredClone(concept.claims[0]), claim_id: `claim:sha256:${(i + 100).toString(16).padStart(64, "0")}`, text: `第 ${i + 1} 則教材重點。` }));
  const texts = concept.claims.map(claim => claim.text);
  fixture.setDesigns({ [concept.concept_id]: sourceDesign(concept, [texts.slice(0, 4).join("\n"), texts.slice(4).join("\n")]) });
  await page.goto('/concept-cards');
  const metadata = page.locator('.library-item .library-metadata');
  await expect(metadata).toContainText('3 張卡片');
  await page.getByRole('button', { name: '開始翻卡', exact: true }).click();
  await expect(page.locator('.card-dock-count')).toContainText('1 / 3');
  await openSavedCardManagement(page);
  await expect(page.locator('.cards-create-summary strong')).toHaveText('已選 2 個概念');
  await expect(page.locator('.cards-selection-heading')).toContainText('已選 2');
  await page.getByRole('checkbox').first().uncheck();
  await expect(page.locator('.cards-create-summary strong')).toHaveText('已選 1 個概念');
  await page.getByRole('button', { name: '保存變更', exact: true }).click();
  await expect(page.locator('.card-dock-count')).toContainText('1 / 1');
  await page.getByRole('navigation', { name: '教材導覽' }).getByRole('link', { name: '翻卡片', exact: true }).click();
  await expect(metadata).toContainText('1 張卡片');
});

test("saved card counts load without card bodies, knowledge structures or artwork", async ({ page }) => {
  await mockCards(page, { saved: true, savedCount: 1267 });
  const expensive: string[] = [];
  page.on('request', request => {
    if (request.url().includes(`/v1/card-sets/${cardSetId}/study`) || request.url().includes(`/v1/card-sets/${cardSetId}/cards?`) || request.url().includes('/knowledge-structures/') || request.url().includes('/assets/ConceptCardArtwork-')) expensive.push(request.url());
  });
  await page.goto('/concept-cards');
  await expect(page.locator('.library-metadata')).toContainText('1267 張卡片');
  await page.reload();
  await expect(page.locator('.library-metadata')).toContainText('1267 張卡片');
  expect(expensive).toEqual([]);
});

test("card generation restores stages after reload, retries failure and keeps full sources", async ({ page }) => {
  const controls = await mockCards(page, { saved: true });
  const state: CardGeneration = { status: "running", stage: "designing", completed: 1, total: 2, error_code: null, cached: 0 };
  controls.setGeneration(state);
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await expect(page.getByRole("progressbar", { name: "概念卡生成進度" })).toHaveAttribute("aria-valuenow", "1");
  await expect(page.locator(".overall-heading")).toContainText("50%");
  await expect(page.locator(".status-timeline [aria-current=step]")).toContainText("整理與設計卡面");
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.reload();
  await expect(page.getByRole("heading", { name: "正在生成概念卡" })).toBeVisible();
  controls.setGeneration({ ...state, status: "failed", stage: "checking", error_code: "CARD_GENERATION_FAILED" });
  await expect(page.getByRole("button", { name: "重試未完成部分" })).toBeVisible();
  await expect(page.locator(".status-timeline [aria-current=step]")).toContainText("已中斷");
  await page.getByRole("button", { name: "重試未完成部分" }).click();
  await expect(page.getByRole("heading", { name: "正在生成概念卡" })).toBeVisible();
  const card = controls.view.concepts[0];
  controls.setDesigns({ [card.concept_id]: sourceDesign(card, ["堆疊：後進先出（LIFO）。"]) });
  controls.setGeneration({ ...state, status: "ready", stage: "complete", completed: 2 });
  await showCardBack(page);
  await expect(page.locator(".visual-concept-card").first()).toBeVisible();
  const drawing = await cardDrawing(page);
  expect(drawing.texts.some(line => line.text.includes("後進先出（LIFO）"))).toBeTruthy();
  await openSources(page);
  await expect(page.locator(".flashcard-point").first()).toContainText(card.claims[0].text);
});

test("concept body previews full points while only its checkbox changes selection", async ({ page }) => {
  const { view } = await mockCards(page);
  await page.goto(mapPath + "/create-cards");
  await page.getByRole("button", { name: "取消全選", exact: true }).click();
  await page.getByRole("button", { name: `預覽「${view.concepts[1].label}」` }).click();
  await expect(page.getByRole("region", { name: "這個概念的重點" })).toContainText(view.concepts[1].claims[0].text);
  await expect(page.locator(".cards-create-summary strong")).toHaveText("已選 0 個概念");
  await page.getByRole("checkbox", { name: view.concepts[1].label, exact: true }).check();
  await expect(page.locator(".cards-create-summary strong")).toHaveText("已選 1 個概念");
});
