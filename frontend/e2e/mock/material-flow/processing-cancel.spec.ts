/**
 * 驗證教材處理期間的取消與移除。
 *
 * 涵蓋情境：取消確認、重整後持續等待移除、發布中的刪除、失敗重試，以及區分一般找不到和已移除。
 * 測試環境：以 mock API 回應驅動前端。
 */

import { expect, test, type Page, type Route } from "@playwright/test";
import type {
  MaterialDiscardView,
  MaterialOutputBinding,
  MaterialProcessingRunView,
} from "../../../src/api/contracts";

import { run as publishedRun } from "../../fixtures/knowledge-map";
import { emptyCelebrationClaim, emptyLearningActivity, emptyCardReviews, learnerIdentity } from "../../fixtures/learning-activity";

const materialId = "11111111-1111-4111-8111-111111111111";
const runId = "22222222-2222-4222-8222-222222222222";
const learnerId = "33333333-3333-4333-8333-333333333333";
const artifactId = "44444444-4444-4444-8444-444444444444";
const runPath = `/materials/${materialId}/runs/${runId}`;
const currentTime = new Date("2026-09-12T12:00:00Z");
const runningRun: MaterialProcessingRunView = {
  schema: "material-processing-run/v1",
  input_source_set_id: artifactId, analysis_saved: false,
  added_sources: [], existing_source_count: 0, structure_changes: null,
  source_names: ["Synthetic.pdf"],
  auto_retry_count: 0,
  auto_retry_reason: null,
  run_id: runId,
  material_id: materialId,
  source_artifact_id: artifactId,
  status: "running",
  progress_stage: "evidence",
  completed_pages: 3,
  completed_units: 3, total_units: 45,
  total_pages: 45,
  cancel_requested_at: null,
  output_binding: null,
  error_code: null,
  created_at: "2026-09-12T11:59:00Z",
  updated_at: "2026-09-12T11:59:59Z",
  completed_at: null,
};
const cancelRequestedRun = (run = runningRun): MaterialProcessingRunView => ({
  ...run,
  cancel_requested_at: currentTime.toISOString(),
  updated_at: currentTime.toISOString(),
});
const removedMaterial: MaterialDiscardView = {
  schema: "material-discard/v1",
  material_id: materialId,
  state: "removed",
};
const removingMaterial: MaterialDiscardView = { ...removedMaterial, state: "removing" };
const apiFailure = (reason_code: string) => ({
  schema: "api-error/v1",
  request_id: materialId,
  reason_code,
  retryable: reason_code === "STORAGE_UNAVAILABLE",
  message: "Request could not be completed.",
});

test.beforeEach(async ({ page }) => {
  await page.clock.install({ time: currentTime });
  await page.clock.pauseAt(currentTime);
  await page.route(/\/v[12]\//, (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/v1/learning-activity/celebrations/claim") {
      expect(route.request().method()).toBe("POST");
      return route.fulfill({ json: emptyCelebrationClaim });
    }
    expect(request.method()).toBe(path === "/v1/session/refresh" ? "POST" : "GET");
    switch (path) {
      case "/v1/topics":
        return route.fulfill({ json: { topics: [] } });
      case "/v1/session":
      case "/v1/session/refresh":
        return route.fulfill({ json: learnerIdentity(learnerId) });
      case `/v1/materials/${materialId}`:
        return route.fulfill({json:{schema:'material-library-item/v1',material_id:materialId,source_artifact_id:artifactId,display_name:'合成測試教材',size_bytes:1000,created_at:runningRun.created_at,latest_attempt:runningRun,available_structures:[],study_sessions:[]}});
      case "/v1/materials":
        return route.fulfill({ json: { schema: "material-library/v1", materials: [] } });
      // 處理頁依教材來源決定步驟列；這份是上傳的教材。
      case `/v1/materials/${materialId}/sources`:
        return route.fulfill({ json: { schema: "material-sources/v1", material_id: materialId, sources: [{
        origin: "upload", source_id: "55555555-5555-4555-8555-555555555555", normalization_id: "55555555-5555-4555-8555-555555555555", original_artifact_id: artifactId,
        display_name: "講義.pdf", analysis_mode: "full", analysis_page_count: 8, included: false, source_kind: "document",
        duration_seconds: null, image_count: null, transcript_source: null, transcript_display_name: null,
        original_name: "講義.pdf", media_type: "application/pdf", status: "ready",
        normalized_artifact_id: artifactId, page_count: 8, error_code: null,
      }] } });
      // 外殼的慶祝動畫讀取學習活動；這些案例不涉及學習紀錄。
      case "/v1/learning-activity":
        return route.fulfill({ json: emptyLearningActivity });
      // 側欄「翻卡片」的不熟卡數；這些案例沒有卡片。
      case "/v1/card-reviews":
        return route.fulfill({ json: emptyCardReviews });
      default:
        throw new Error(`Unexpected cancellation request: ${request.method()} ${path}`);
    }
  });
  page.on("dialog", () => {
    throw new Error("native confirmation is not allowed");
  });
});

async function mockRun(page: Page, getRun: () => MaterialProcessingRunView | null) {
  let reads = 0;
  await page.route(`**/v1/material-processing-runs/${runId}`, (route) => {
    expect(route.request().method()).toBe("GET");
    reads++;
    const run = getRun();
    return run
      ? route.fulfill({ json: run })
      : route.fulfill({ status: 404, json: apiFailure("RESOURCE_NOT_FOUND") });
  });
  return () => reads;
}

async function mockDiscard(page: Page, respond: (route: Route, attempt: number) => Promise<void>) {
  let deletes = 0;
  await page.route(`**/v1/materials/${materialId}`, (route) => {
    const request = route.request();
    if(request.method()==="GET")return route.fallback();
    expect(request.method()).toBe("DELETE");
    return respond(route, ++deletes);
  });
  return () => deletes;
}

async function openDiscardConfirmation(page: Page) {
  await page.getByRole("button", { name: "取消並刪除教材", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "確定要取消處理並刪除這份教材嗎？", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "繼續處理", exact: true })).toBeFocused();
  await expect(page.locator(".cancel-confirmation")).toContainText(
    "既有的知識地圖、學習進度、題目與作答紀錄",
  );
}

async function confirmDiscard(page: Page) {
  await openDiscardConfirmation(page);
  await page.getByRole("button", { name: "確認刪除", exact: true }).click();
}

for (const viewport of [
  { width: 1536, height: 1024 },
  { width: 390, height: 844 },
]) {
  test(`pending cancel-and-remove requires confirmation and leaves no card at ${viewport.width}px`, async ({
    page,
  }) => {
    await page.setViewportSize(viewport);
    await mockRun(page, () => ({
      ...runningRun,
      status: "pending",
      progress_stage: "queued",
      completed_pages: 0,
      total_pages: null,
    }));
    const deletes = await mockDiscard(page, (route) =>
      route.fulfill({ status: 202, json: removedMaterial }),
    );
    await page.goto(runPath);
    await openDiscardConfirmation(page);
    expect(deletes()).toBe(0);
    await page.getByRole("button", { name: "繼續處理", exact: true }).click();
    await expect(page.getByRole("button", { name: "取消並刪除教材", exact: true })).toBeFocused();
    await openDiscardConfirmation(page);
    await page.keyboard.press("Tab");
    await expect(page.getByRole("button", { name: "確認刪除", exact: true })).toBeFocused();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(viewport.width);
    await page.keyboard.press("Escape");
    await expect(page.getByRole("button", { name: "取消並刪除教材", exact: true })).toBeFocused();
    expect(deletes()).toBe(0);
    await confirmDiscard(page);
    await expect(page).toHaveURL(/\/materials$/);
    await expect(page.getByRole("heading", { name: "尚未有學習教材", exact: true })).toBeVisible();
    expect(deletes()).toBe(1);
  });
}

test("accepted discard keeps polling, survives reload and treats the later 404 as removed", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1536, height: 1024 });
  let state = runningRun;
  let missing = false;
  let release!: () => void;
  const pending = new Promise<void>((resolve) => {
    release = resolve;
  });
  const reads = await mockRun(page, () => (missing ? null : state));
  const deletes = await mockDiscard(page, async (route) => {
    await pending;
    state = cancelRequestedRun(state);
    await route.fulfill({ status: 202, json: removingMaterial });
  });
  await page.goto(runPath);
  await openDiscardConfirmation(page);
  await page.getByRole("button", { name: "確認刪除", exact: true }).evaluate((button) => {
    (button as HTMLButtonElement).click();
    (button as HTMLButtonElement).click();
  });
  await expect(page.getByText("正在送出刪除要求…", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "確認刪除", exact: true })).toBeDisabled();
  await expect.poll(deletes).toBe(1);
  const initialReads = reads();
  await page.clock.runFor(3_000);
  await expect.poll(reads).toBeGreaterThan(initialReads);
  release();
  await expect(
    page.getByRole("heading", { name: "正在取消並刪除教材", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "取消並刪除教材", exact: true })).toHaveCount(0);
  await expect(page).toHaveURL(new RegExp(`/runs/${runId}$`));
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "正在取消並刪除教材", exact: true }),
  ).toBeVisible();
  state = { ...state, status: "cancelled", completed_at: currentTime.toISOString() };
  await page.clock.runFor(1500);
  await expect(page.getByRole("heading", { name: "正在刪除教材…", exact: true })).toBeVisible();
  missing = true;
  await page.clock.runFor(1500);
  await expect(page).toHaveURL(/\/materials$/);
  await expect(page.getByRole("heading", { name: "無法讀取處理狀態", exact: true })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "尚未有學習教材", exact: true })).toBeVisible();
  expect(deletes()).toBe(1);
});

test("publishing finishes safely while accepted deletion keeps polling to purge", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1536, height: 1024 });
  let state = runningRun;
  let gone = false;
  await mockRun(page, () => (gone ? null : state));
  const deletes = await mockDiscard(page, (route) => {
    state = { ...runningRun, progress_stage: "publishing", completed_pages: 45 };
    return route.fulfill({ status: 202, json: removingMaterial });
  });
  await page.goto(runPath);
  await confirmDiscard(page);
  await expect(
    page.getByRole("heading", { name: "正在取消並刪除教材", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
  state = {
    ...state,
    status: "succeeded",
    progress_stage: "completed",
    completed_at: currentTime.toISOString(),
    output_binding: { ...publishedRun.output_binding, page_count: 45 } as MaterialOutputBinding,
  };
  await page.clock.runFor(1500);
  await expect(page.getByRole("heading", { name: "正在刪除教材…", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "開啟知識地圖", exact: true })).toHaveCount(0);
  gone = true;
  await page.clock.runFor(1500);
  await expect(page).toHaveURL(/\/materials$/);
  await expect(page.getByRole("heading", { name: "尚未有學習教材", exact: true })).toBeVisible();
  expect(deletes()).toBe(1);
});

test("semantics DELETE 503 keeps processing and polling; confirmation can retry", async ({
  page,
}) => {
  const reads = await mockRun(page, () => ({ ...runningRun, progress_stage: "semantics" }));
  const deletes = await mockDiscard(page, (route, attempt) =>
    attempt === 1
      ? route.fulfill({ status: 503, json: apiFailure("STORAGE_UNAVAILABLE") })
      : route.fulfill({ status: 202, json: removingMaterial }),
  );
  await page.goto(runPath);
  await confirmDiscard(page);
  await expect(page.getByRole("heading", { name: "正在分析教材", exact: true })).toBeVisible();
  await expect(page.getByRole("alert")).toContainText("無法送出刪除要求");
  await expect(page.getByRole("button", { name: "確認刪除", exact: true })).toBeEnabled();
  expect(deletes()).toBe(1);
  const initialReads = reads();
  await page.clock.runFor(3_000);
  await expect.poll(reads).toBeGreaterThan(initialReads);
  await page.getByRole("button", { name: "確認刪除", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "正在取消並刪除教材", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
  expect(deletes()).toBe(2);
});

test("an ordinary GET 404 shows the not-found page without accepted discard", async ({ page }) => {
  await mockRun(page, () => null);
  await page.goto(runPath);
  // 不存在的處理紀錄顯示「找不到」頁並保留原網址，不當成刪除完成而導回我的群島。
  await expect(page.getByRole("heading", { name: "找不到這次處理", exact: true })).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`/runs/${runId}$`));
});

test("cancelled run stops polling and requires explicit removal", async ({ page }) => {
  const reads = await mockRun(page, () => ({
    ...cancelRequestedRun(),
    status: "cancelled",
    completed_at: currentTime.toISOString(),
  }));
  const deletes = await mockDiscard(page, (route) =>
    route.fulfill({ status: 202, json: removedMaterial }),
  );
  await page.goto(runPath);
  await expect(page.getByRole("heading", { name: "已取消教材處理", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "取消並刪除教材", exact: true })).toHaveCount(0);
  await page.clock.runFor(5_000);
  expect(reads()).toBe(1);
  expect(deletes()).toBe(0);
  await page.getByRole("button", { name: "刪除教材", exact: true }).click();
  await page.getByRole("button", { name: "確認刪除", exact: true }).click();
  await expect(page).toHaveURL(/\/materials$/);
  await expect(page.getByRole("heading", { name: "尚未有學習教材", exact: true })).toBeVisible();
  expect(deletes()).toBe(1);
});

test("persisted GET discard intent takes precedence over late DELETE transport failure", async ({
  page,
}) => {
  let state = runningRun;
  let release!: () => void;
  const pending = new Promise<void>((resolve) => {
    release = resolve;
  });
  await mockRun(page, () => state);
  const deletes = await mockDiscard(page, async (route) => {
    state = cancelRequestedRun();
    await pending;
    await route.abort("connectionreset");
  });
  await page.goto(runPath);
  await confirmDiscard(page);
  await expect.poll(deletes).toBe(1);
  await page.clock.runFor(1500);
  await expect(
    page.getByRole("heading", { name: "正在取消並刪除教材", exact: true }),
  ).toBeVisible();
  const settled = page.waitForEvent(
    "requestfailed",
    (request) =>
      request.method() === "DELETE" &&
      new URL(request.url()).pathname === `/v1/materials/${materialId}`,
  );
  release();
  await settled;
  // 等送出流程結束後再檢查，避免在 catch 處理失敗之前就通過斷言。
  await expect(page.getByText("正在送出刪除要求…", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("alert")).toHaveCount(0);
  await expect(
    page.getByRole("heading", { name: "正在取消並刪除教材", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "取消並刪除教材", exact: true })).toHaveCount(0);
  expect(deletes()).toBe(1);
});
