/**
 * 驗證教材管理選單的改名與移除。
 *
 * 涵蓋情境：鍵盤及觸控操作、失敗重試、移除期間的操作限制和晚到資料。
 * 測試環境：以 mock API 回應驅動前端。
 */

import { expect, test, type Page } from "@playwright/test";
import type { MaterialLibraryItem } from "../../../src/api/contracts";
import { emptyCelebrationClaim, emptyLearningActivity, emptyCardReviews, learnerIdentity } from "../../fixtures/learning-activity";

const id = (value: number) => `10000000-0000-4000-8000-${String(value).padStart(12, "0")}`;
const revision = `knowledge-structure:sha256:${"a".repeat(64)}`;
const created = "2026-09-12T12:00:00Z";
const longName = "資料結構補充講義_" + "VeryLongUnbrokenMaterialFilename".repeat(4) + ".pdf";

function item(
  index: number,
  state: "no-run" | "failed" | "cancelled" | "running" | "pending" | "succeeded" | "partial",
  map = false,
  study = false,
): MaterialLibraryItem {
  const success = state === "succeeded" || state === "partial";
  return {
    schema: "material-library-item/v1",
    material_id: id(index),
    source_artifact_id: id(index + 100),
    display_name: index === 4 ? longName : `資料結構 第 ${index} 章.pdf`,
    size_bytes: 1024,
    created_at: created,
    latest_attempt:
      state === "no-run"
        ? null
        : {
            run_id: id(index + 200),
            status: state,
            progress_stage: success ? "completed" : state === "pending" ? "queued" : "semantics",
            completed_pages: success ? 4 : 0,
            total_pages: state === "pending" ? null : 4,
            error_code: state === "failed" ? "NO_USABLE_EVIDENCE" : null,
            cancel_requested_at: state === "cancelled" ? created : null,
            created_at: created,
          },
    available_structures: map
      ? [
          {
            run_id: id(index + 300),
            knowledge_structure_revision: revision,
            created_at: created,
            status: state === "partial" ? "partial" : "succeeded",
          },
        ]
      : [],
    study_sessions: study
      ? [
          {
            study_session_id: id(index + 400),
            run_id: id(index + 300),
            knowledge_structure_revision: revision,
            status: "active",
            current_concept_id: null,
            started_at: created,
          },
        ]
      : [],
  };
}

test.beforeEach(async ({ page }) => {
  await page.clock.install({ time: new Date(created) });
  await page.clock.pauseAt(new Date(created));
  await page.route(/\/v[12]\//, (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/v1/learning-activity/celebrations/claim") {
      expect(route.request().method()).toBe("POST");
      return route.fulfill({ json: emptyCelebrationClaim });
    }
    if (["/v1/session", "/v1/session/refresh"].includes(path)) {
      expect(route.request().method()).toBe(path.endsWith("/refresh") ? "POST" : "GET");
      return route.fulfill({ json: learnerIdentity(id(900)) });
    }
    if (path === "/v1/topics") {
      expect(route.request().method()).toBe("GET");
      return route.fulfill({ json: { topics: [] } });
    }
    if (path === "/v1/source-capabilities") {
      expect(route.request().method()).toBe("GET");
      return route.fulfill({
        json: {
          schema: "source-capabilities/v2", max_request_bytes: 104857600, max_images: 50, max_media_seconds: 7200, youtube: false,
          formats: [{ extension: ".pdf", media_type: "application/pdf", max_bytes: 104857600, kind: "document" }],
        },
      });
    }
    // 外殼的慶祝動畫讀取學習活動；這些案例不涉及學習紀錄。
    if (path === "/v1/learning-activity") return route.fulfill({ json: emptyLearningActivity });
    // 側欄「翻卡片」的不熟卡數；這些案例沒有卡片。
    if (path === "/v1/card-reviews") return route.fulfill({ json: emptyCardReviews });
    // 我的群島卡片讀概念進度摘要；這些案例不涉及進度，回 404 就只少顯示「點亮」進度。
    if (path.endsWith("/progress-summary")) return route.fulfill({ status: 404, json: {} });
    throw new Error(`Unexpected material management request: ${route.request().method()} ${path}`);
  });
});

function managementOpener(card: ReturnType<Page["locator"]>) {
  return card.getByRole("button", { name: /^管理「/ });
}

async function mockLibrary(page: Page, readItems: () => MaterialLibraryItem[]) {
  let reads = 0;
  await page.route("**/v1/materials", (route) => {
    expect(route.request().method()).toBe("GET");
    reads++;
    return route.fulfill({ json: { schema: "material-library/v1", materials: readItems() } });
  });
  return () => reads;
}

for (const viewport of [
  { width: 1536, height: 1024 },
  { width: 390, height: 844 },
]) {
  test(`all material states have keyboard management without changing primary actions at ${viewport.width}px`, async ({
    page,
  }) => {
    await page.setViewportSize(viewport);
    const items = [
      item(1, "no-run"),
      item(2, "pending"),
      item(3, "running"),
      item(4, "failed"),
      item(5, "partial", true),
      item(6, "succeeded", true),
      item(7, "succeeded", true, true),
      item(8, "cancelled"),
    ];
    await mockLibrary(page, () => items);
    const primary = [
      "建立知識地圖",
      "查看進度",
      "查看進度",
      "查看問題",
      "開啟知識地圖",
      "開啟知識地圖",
      "繼續學習",
      "建立知識地圖",
    ];
    const mutations: string[] = [];
    page.on("request", (request) => {
      if (new URL(request.url()).pathname.startsWith("/v1/materials") && request.method() !== "GET")
        mutations.push(request.url());
    });
    await page.goto("/materials");
    const cards = page.getByRole("article");
    await expect(cards).toHaveCount(items.length);
    for (let index = 0; index < items.length; index++) {
      const card = cards.nth(index);
      const actions = card.locator(".state-actions").getByRole("button");
      const before = await actions.allTextContents();
      await expect(card.locator(".primary-button")).toHaveText(primary[index]);
      const menu = card.getByRole("button", {
        name: `管理「${items[index].display_name}」`,
        exact: true,
      });
      await expect(menu).toBeVisible();
      await expect(
        card.locator(".state-actions").getByRole("button", { name: "刪除教材", exact: true }),
      ).toHaveCount(0);
      await menu.press("Enter");
      await expect(card.getByRole("button", { name: "重新命名", exact: true })).toBeVisible();
      await expect(card.getByRole("button", { name: "刪除教材", exact: true })).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(menu).toBeFocused();
      await expect(card.locator("details")).not.toHaveAttribute("open", "");
      await menu.click();
      await card.getByRole("button", { name: "刪除教材", exact: true }).click();
      const confirmation = card.getByRole("group", { name: "刪除教材確認" });
      await expect(confirmation.getByRole("button", { name: "取消", exact: true })).toBeFocused();
      const text = await confirmation.innerText();
      expect(text).toContain("確定刪除教材與相關資料？");
      expect(text).not.toMatch(/將刪除|會先停止|此操作無法復原/);
      expect(text).not.toMatch(/處理紀錄|轉換產物|學習進度/);
      await expect(actions).toHaveText(before);
      await page.keyboard.press("Escape");
      await expect(menu).toBeFocused();
      await expect(confirmation).toBeHidden();
      await expect(actions).toHaveText(before);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
      true,
    );
    expect(mutations).toEqual([]);
  });

  test(`rename retries a failure and keeps the card in place at ${viewport.width}px`, async ({
    page,
  }) => {
    await page.setViewportSize(viewport);
    let items = [item(1, "succeeded", true, true), item(2, "no-run")];
    items[0].display_name = "中文舊教材.pdf";
    let writes = 0;
    let fail = true;
    const reads = await mockLibrary(page, () => items);
    await page.route(`**/v1/materials/${items[0].material_id}/rename`, (route) => {
      writes++;
      expect(route.request().method()).toBe("POST");
      expect(route.request().headers()["idempotency-key"]).toBeUndefined();
      expect(route.request().postDataJSON()).toEqual({
        schema: "material-rename/v1",
        display_name: "作業系統 第五章",
      });
      if (fail)
        return route.fulfill({
          status: 503,
          json: {
            schema: "api-error/v1",
            request_id: id(999),
            reason_code: "STORAGE_UNAVAILABLE",
            retryable: true,
            message: "Request could not be completed.",
          },
        });
      items = [{ ...items[0], display_name: "作業系統 第五章" }, items[1]];
      return route.fulfill({ json: items[0] });
    });
    await page.goto("/materials");
    const card = page.getByRole("article").first();
    const opener = managementOpener(card);
    await opener.click();
    await card.getByRole("button", { name: "重新命名", exact: true }).click();
    const input = card.getByRole("textbox", { name: "教材名稱", exact: true });
    await expect(input).toBeFocused();
    await expect(input).toHaveValue("中文舊教材.pdf");
    await input.press("Escape");
    await expect(opener).toBeFocused();
    expect(writes).toBe(0);
    await opener.click();
    await card.getByRole("button", { name: "重新命名", exact: true }).click();
    await input.fill("   ");
    await expect(card.getByRole("button", { name: "儲存", exact: true })).toBeDisabled();
    await input.fill("  作業系統 第五章  ");
    await input.press("Enter");
    await expect(card.getByRole("alert")).toContainText("無法重新命名教材");
    await expect(input).toBeFocused();
    fail = false;
    await input.press("Enter");
    await expect(card.getByRole("heading")).toHaveText("作業系統 第五章");
    await expect(opener).toBeFocused();
    expect(reads()).toBe(1);
    expect(writes).toBe(2);
  });

  test(`published material deletion retries a failure and prevents duplicate submission at ${viewport.width}px`, async ({
    page,
  }) => {
    await page.setViewportSize(viewport);
    let items = [item(1, "succeeded", true, true), item(2, "no-run")];
    let deletes = 0;
    let release!: () => void;
    const pending = new Promise<void>((resolve) => {
      release = resolve;
    });
    await mockLibrary(page, () => items);
    await page.route(`**/v1/materials/${items[0].material_id}`, async (route) => {
      expect(route.request().method()).toBe("DELETE");
      deletes++;
      if (deletes === 1)
        return route.fulfill({
          status: 503,
          json: {
            schema: "api-error/v1",
            request_id: id(999),
            reason_code: "STORAGE_UNAVAILABLE",
            retryable: true,
            message: "Request could not be completed.",
          },
        });
      await pending;
      const removed = items[0];
      items = items.slice(1);
      return route.fulfill({
        status: 202,
        json: { schema: "material-discard/v1", material_id: removed.material_id, state: "removed" },
      });
    });
    await page.goto("/materials");
    const card = page.getByRole("article").first();
    const opener = managementOpener(card);
    await opener.click();
    await card.getByRole("button", { name: "刪除教材", exact: true }).click();
    const confirm = card.getByRole("group", { name: "刪除教材確認" });
    await expect(confirm.getByText("確定刪除教材與相關資料？", { exact: true })).toBeVisible();
    await expect(confirm.getByRole("button", { name: "取消", exact: true })).toBeFocused();
    await confirm.getByRole("button", { name: "取消", exact: true }).click();
    expect(deletes).toBe(0);
    await opener.click();
    await card.getByRole("button", { name: "刪除教材", exact: true }).click();
    await confirm.getByRole("button", { name: "確認刪除", exact: true }).click();
    await expect(card.getByRole("alert")).toContainText("無法刪除教材。資料服務暫時無法使用");
    await expect(confirm.getByRole("button", { name: "取消", exact: true })).toBeFocused();
    await expect(confirm.getByRole("button", { name: "確認刪除", exact: true })).toBeEnabled();
    await expect(page.getByRole("article")).toHaveCount(2);
    expect(deletes).toBe(1);
    await confirm.getByRole("button", { name: "確認刪除", exact: true }).evaluate((element) => {
      (element as HTMLButtonElement).click();
      (element as HTMLButtonElement).click();
    });
    await expect.poll(() => deletes).toBe(2);
    await expect(confirm.getByRole("button", { name: "正在刪除…", exact: true })).toBeDisabled();
    release();
    await expect(page.getByRole("article")).toHaveCount(1);
    await expect(page.getByRole("article").getByRole("heading")).toHaveText(items[0].display_name);
    expect(deletes).toBe(2);
  });
}

test("removing publishing material disables all actions and polls until absent", async ({
  page,
}) => {
  let items = [item(1, "running", true, true), item(2, "no-run")];
  let deletes = 0;
  items[0].latest_attempt!.progress_stage = "publishing";
  const target = items[0];
  const reads = await mockLibrary(page, () => items);
  await page.route(`**/v1/materials/${target.material_id}`, (route) => {
    expect(route.request().method()).toBe("DELETE");
    deletes++;
    return route.fulfill({
      status: 202,
      json: { schema: "material-discard/v1", material_id: target.material_id, state: "removing" },
    });
  });
  await page.goto("/materials");
  const card = page.getByRole("article", { name: target.display_name, exact: true });
  await card.getByRole("button", { name: /^管理「/ }).click();
  await card.getByRole("button", { name: "刪除教材", exact: true }).click();
  await expect(card.getByRole("group", { name: "刪除教材確認" }).getByText("確定刪除教材與相關資料？", { exact: true })).toBeVisible();
  await card.getByRole("button", { name: "確認刪除", exact: true }).click();
  await expect(card.getByRole("status")).toHaveText("正在刪除…");
  const actions = card.locator(".state-actions").getByRole("button");
  await expect(actions).toHaveText(["繼續學習", "地圖", "查看進度", "卡片", "Podcast"]);
  for (const action of await actions.all()) await expect(action).toBeDisabled();
  await expect(card.getByRole("link")).toHaveCount(0);
  await expect(card.locator(".material-management-menu")).toHaveCount(0);
  const previous = reads();
  items = items.slice(1);
  await page.clock.runFor(3000);
  await expect.poll(reads).toBeGreaterThan(previous);
  await expect(card).toHaveCount(0);
  await expect(page.getByRole("article")).toHaveCount(1);
  expect(deletes).toBe(1);
  const stopped = reads();
  await page.clock.runFor(6000);
  expect(reads()).toBe(stopped);
});

test("a pre-rename poll cannot restore the old title", async ({ page }) => {
  let target = item(1, "running");
  target.display_name = "old title";
  let reads = 0;
  let release!: () => void;
  const pending = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/v1/materials", async (route) => {
    expect(route.request().method()).toBe("GET");
    reads++;
    const snapshot = structuredClone(target);
    if (reads === 2) await pending;
    return route.fulfill({ json: { schema: "material-library/v1", materials: [snapshot] } });
  });
  await page.route(`**/v1/materials/${target.material_id}/rename`, (route) => {
    expect(route.request().method()).toBe("POST");
    expect(route.request().postDataJSON()).toEqual({
      schema: "material-rename/v1",
      display_name: "new title",
    });
    target = { ...target, display_name: "new title" };
    return route.fulfill({ json: target });
  });
  await page.goto("/materials");
  await expect(page.getByRole("article").getByRole("heading")).toHaveText("old title");
  await page.clock.runFor(3000);
  await expect.poll(() => reads).toBe(2);
  await page.getByRole("button", { name: /^管理「/ }).click();
  await page.getByRole("button", { name: "重新命名", exact: true }).click();
  await page.getByRole("textbox", { name: "教材名稱", exact: true }).fill("new title");
  await page.getByRole("button", { name: "儲存", exact: true }).click();
  const heading = page.getByRole("article").getByRole("heading");
  await expect(heading).toHaveText("new title");
  const response = page.waitForResponse("**/v1/materials");
  release();
  await (await response).finished();
  // 留在下一次 polling 前，讓舊回應有機會完成解析與 React 更新。
  await page.clock.runFor(50);
  await expect(heading).toHaveText("new title");
});

for (const touch of [false, true])
  test.describe(`management dismissal with ${touch ? "touch" : "mouse"}`, () => {
    test.use({
      viewport: touch ? { width: 390, height: 844 } : { width: 1536, height: 1024 },
      hasTouch: touch,
    });
    test("outside interaction, exclusive opening and menu actions preserve focus", async ({
      page,
    }) => {
      let firstItem = item(1, "succeeded", true, true);
      const secondItem = item(2, "no-run");
      let renames = 0;
      let deletes = 0;
      await mockLibrary(page, () => [firstItem, secondItem]);
      await page.route(`**/v1/materials/${firstItem.material_id}/rename`, (route) => {
        renames++;
        expect(route.request().method()).toBe("POST");
        expect(route.request().postDataJSON()).toEqual({
          schema: "material-rename/v1",
          display_name: "資料結構導論",
        });
        firstItem = { ...firstItem, display_name: "資料結構導論" };
        return route.fulfill({ json: firstItem });
      });
      await page.route(`**/v1/materials/${firstItem.material_id}`, (route) => {
        if (route.request().method() === "DELETE") deletes++;
        return route.fulfill({ json: firstItem });
      });
      await page.route(`**/v1/materials/${firstItem.material_id}/sources`, (route) =>
        route.fulfill({
          json: { schema: "material-sources/v1", material_id: firstItem.material_id, sources: [] },
        }),
      );
      await page.goto("/materials");
      const cards = page.getByRole("article");
      const first = cards.nth(0);
      const second = cards.nth(1);
      const menu = first.locator("details");
      const otherMenu = second.locator("details");
      const trigger = managementOpener(first);
      const otherTrigger = managementOpener(second);
      const activate = async (
        locator: ReturnType<Page["locator"]>,
        position?: { x: number; y: number },
      ) => {
        if (touch) await locator.tap({ position });
        else await locator.click({ position });
      };
      await expect(cards).toHaveCount(2);
      const before = await first.boundingBox();
      const closed = async () => {
        await expect(menu).toHaveJSProperty("open", false);
        await expect(menu.locator("button").first()).toBeHidden();
      };
      for (const outside of [
        { locator: page.locator(".app-main"), position: { x: 5, y: 5 } },
        { locator: first.getByRole("heading"), position: { x: 5, y: 5 } },
        { locator: second.getByRole("heading") },
        { locator: page.getByRole("heading", { level: 1 }) },
        // 側欄（手機是頂端一列）角落的留白，不會吸附到任何入口。
        { locator: page.locator(".rail"), position: { x: 4, y: 4 } },
      ]) {
        await activate(trigger);
        await expect(menu).toHaveJSProperty("open", true);
        await expect(menu.getByRole("button", { name: "來源與更新", exact: true })).toBeVisible();
        await activate(outside.locator, outside.position);
        await closed();
      }
      await activate(trigger);
      await activate(otherTrigger);
      await closed();
      await expect(otherMenu).toHaveJSProperty("open", true);
      await expect(page.locator(".material-management-menu[open]")).toHaveCount(1);
      await activate(trigger);
      await expect(otherMenu).toHaveJSProperty("open", false);
      await expect(menu).toHaveJSProperty("open", true);
      // 選單內移動焦點不關閉，Escape 回到原 trigger。
      await menu.getByRole("button", { name: "重新命名", exact: true }).focus();
      await expect(menu).toHaveJSProperty("open", true);
      await page.keyboard.press("Escape");
      await closed();
      await expect(trigger).toBeFocused();
      await page.keyboard.press("Enter");
      await expect(menu).toHaveJSProperty("open", true);
      await page.getByRole("heading", { level: 1 }).focus();
      await closed();
      await expect(page.getByRole("heading", { level: 1 })).toBeFocused();
      await trigger.scrollIntoViewIfNeeded();
      const after = await first.boundingBox();
      expect(after!.width).toBe(before!.width);
      expect(after!.height).toBe(before!.height);

      await activate(trigger);
      await activate(menu.getByRole("button", { name: "重新命名", exact: true }));
      await closed();
      const input = first.getByRole("textbox", { name: "教材名稱", exact: true });
      await expect(input).toBeFocused();
      await input.fill("資料結構導論");
      await activate(first.getByRole("button", { name: "儲存", exact: true }));
      await expect(first.getByRole("heading")).toHaveText("資料結構導論");
      await expect(trigger).toBeFocused();
      expect(renames).toBe(1);
      await activate(trigger);
      await activate(menu.getByRole("button", { name: "刪除教材", exact: true }));
      await closed();
      await expect(first.getByRole("group", { name: "刪除教材確認" })).toBeVisible();
      await expect(first.getByRole("button", { name: "取消", exact: true })).toBeFocused();
      await page.keyboard.press("Escape");
      await expect(trigger).toBeFocused();
      expect(deletes).toBe(0);
      await activate(trigger);
      await activate(menu.getByRole("button", { name: "來源與更新", exact: true }));
      await expect(page).toHaveURL(new RegExp(`/materials/${firstItem.material_id}/sources$`));
      await expect(page.getByRole("heading", { name: "原始檔案", exact: true })).toBeVisible();
      await expect(page.getByRole("button", {name:"新增來源",exact:true})).toBeEnabled();
      await expect(page.locator(".material-management-menu[open]")).toHaveCount(0);
    });
  });
