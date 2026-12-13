/**
 * 驗證從教材書架管理多個來源。
 *
 * 涵蓋情境：開啟來源管理、檢視各檔案，並在轉換期間更新狀態。
 * 測試環境：以 mock API 回應驅動前端。
 */

import { materialSources, sourceFixtureId as uuid } from "../../fixtures/material-sources";
import { expect, test } from "@playwright/test";
import type { MaterialLibraryItem, SourceView } from "../../../src/api/contracts";
import { emptyCelebrationClaim, emptyLearningActivity, emptyCardReviews, learnerIdentity } from "../../fixtures/learning-activity";

const materialId = uuid(1);
const learnerId = uuid(2);
const runId = uuid(3);
const pdfPreviewId = uuid(40);
const officePreviewId = uuid(41);
const officeName = "第二章_樹的走訪與練習題_".repeat(5) + ".ppt";
const initialSources: SourceView[] = [
  {
    source_id: uuid(10),
    normalization_id: uuid(20),
    display_name: "第一章.pdf", analysis_mode: "full", analysis_page_count: 12, origin: "upload",
    duration_seconds: null, image_count: null, transcript_source: null, transcript_display_name: null,
    original_artifact_id: uuid(30),
    source_kind: "document",
    original_name: "第一章.pdf",
    media_type: "application/pdf",
    status: "ready",
    normalized_artifact_id: pdfPreviewId,
    page_count: 12,
    error_code: null,
    included: true,
  },
  {
    source_id: uuid(11),
    normalization_id: uuid(21),
    display_name: officeName, analysis_mode: "full", analysis_page_count: null, origin: "upload",
    duration_seconds: null, image_count: null, transcript_source: null, transcript_display_name: null,
    original_artifact_id: uuid(31),
    source_kind: "document",
    original_name: officeName,
    media_type: "application/vnd.ms-powerpoint",
    status: "running",
    normalized_artifact_id: null,
    page_count: null,
    error_code: null,
    included: false,
  },
  {
    source_id: uuid(12),
    normalization_id: uuid(22),
    display_name: "補充.docx", analysis_mode: "full", analysis_page_count: null, origin: "upload",
    duration_seconds: null, image_count: null, transcript_source: null, transcript_display_name: null,
    original_artifact_id: uuid(32),
    source_kind: "document",
    original_name: "補充.docx",
    media_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    status: "failed",
    normalized_artifact_id: null,
    page_count: null,
    error_code: "NORMALIZATION_FAILED",
    included: false,
  },
];
const item: MaterialLibraryItem = {
  schema: "material-library-item/v1",
  material_id: materialId,
  source_artifact_id: pdfPreviewId,
  display_name: "資料結構",
  size_bytes: 1200,
  created_at: "2026-09-20T00:00:00Z",
  source_count: initialSources.length,
  latest_attempt: null,
  available_structures: [
    {
      run_id: runId,
      knowledge_structure_revision: `knowledge-structure:sha256:${"a".repeat(64)}`,
      status: "partial",
      created_at: "2026-09-20T00:00:00Z",
    },
  ],
  study_sessions: [],
};

for (const width of [1536, 390]) {
  test(`multi-source bookshelf opens source management and polls conversion at ${width}px`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.clock.install();
    await page.clock.pauseAt(new Date());
    const sources = structuredClone(initialSources);
    let reads = 0;
    await page.route(/\/v[12]\//, (route) => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      if (path === "/v1/learning-activity/celebrations/claim") {
        expect(route.request().method()).toBe("POST");
        return route.fulfill({ json: emptyCelebrationClaim });
      }
      expect(request.method()).toBe(path === "/v1/session/refresh" ? "POST" : "GET");
      switch (path) {
        case "/v1/session":
        case "/v1/session/refresh":
          return route.fulfill({ json: learnerIdentity(learnerId) });
        case "/v1/topics":
          return route.fulfill({ json: { topics: [] } });
        case "/v1/materials":
          return route.fulfill({ json: { schema: "material-library/v1", materials: [item] } });
        case `/v1/materials/${materialId}`:
          return route.fulfill({ json: item });
        case "/v1/source-capabilities":
          return route.fulfill({
            json: {
              schema: "source-capabilities/v2", max_request_bytes: 104857600, max_images: 50, max_media_seconds: 7200, youtube: false,
              formats: [{ extension: ".pdf", media_type: "application/pdf", max_bytes: 104857600, kind: "document" }],
            },
          });
        case `/v1/materials/${materialId}/sources`:
          reads++;
          return route.fulfill({
            json: materialSources(materialId, sources),
          });
        // 外殼的慶祝動畫讀取學習活動；這些案例不涉及學習紀錄。
        case "/v1/learning-activity":
          return route.fulfill({ json: emptyLearningActivity });
        default:
          // 側欄「翻卡片」的不熟卡數；這些案例沒有卡片。
          if (path === "/v1/card-reviews") return route.fulfill({ json: emptyCardReviews });
          if (path.endsWith("/progress-summary")) return route.fulfill({ status: 404, json: {} }); // 我的群島卡片讀進度摘要；這些案例不涉及進度。
          throw new Error(`Unexpected library source request: ${request.method()} ${path}`);
      }
    });
    await page.goto("/materials");
    const card = page.getByRole("article", { name: item.display_name, exact: true });
    await expect(card).toContainText("3 個檔案");
    await expect(card).not.toContainText(
      /來源檔案|第一章.pdf|轉換後 PDF|下載原檔|最新處理|教材轉換|先前題目與作答|partial|needs_review/,
    );
    await expect(card.locator(".library-state")).toHaveCount(0);
    await expect(card.locator(".primary-button")).toHaveText("開啟知識地圖");
    await expect(card.locator(".state-actions > :is(button, a)")).toHaveText(["開啟知識地圖", "卡片", "Podcast"]);
    await page.clock.runFor(5_000);
    expect(reads).toBe(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
      true,
    );
    await card.getByRole("button", { name: "管理「資料結構」", exact: true }).click();
    await card.getByRole("button", { name: "來源與更新", exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/materials/${materialId}/sources$`));
    const rows = page.getByRole("region", { name: "原始檔案", exact: true }).locator(".source-row");
    await expect(rows.locator(".source-name")).toHaveText(
      sources.map((source) => source.original_name),
    );
    for (const [index, source] of sources.entries())
      await expect(
        rows.nth(index).getByRole("link", { name: "下載原檔", exact: true }),
      ).toHaveAttribute("href", `/v1/artifacts/${source.original_artifact_id}/download`);
    await expect(rows.nth(0).getByRole("link", { name: "預覽 PDF", exact: true })).toHaveAttribute(
      "href",
      `/v1/artifacts/${pdfPreviewId}`,
    );
    await expect(rows.nth(1).getByRole("status")).toHaveText("正在轉換…");
    await expect(rows.nth(1).getByRole("link", { name: "預覽 PDF", exact: true })).toHaveCount(0);
    await expect(rows.nth(2).getByRole("status")).toHaveText("轉換失敗");
    await expect(rows.nth(2).getByRole("link", { name: "預覽 PDF", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", {name:"新增來源",exact:true})).toBeEnabled();
    await expect(
      page.getByText("無法載入上傳限制，請重新整理後再試。", { exact: true }),
    ).toHaveCount(0);
    // 先驗證尚未完成時會繼續讀取，再讓下一次輪詢取得 ready 狀態。
    await page.clock.runFor(5_000);
    await expect.poll(() => reads).toBeGreaterThanOrEqual(2);
    await expect(rows.nth(1).getByRole("status")).toHaveText("正在轉換…");
    sources[1] = {
      ...sources[1],
      status: "ready",
      normalized_artifact_id: officePreviewId,
      page_count: 20,
    };
    await page.clock.runFor(5_000);
    await expect(rows.nth(1).getByRole("link", { name: "預覽 PDF", exact: true })).toHaveAttribute(
      "href",
      `/v1/artifacts/${officePreviewId}`,
    );
    await expect(rows.nth(1).getByRole("status")).toHaveCount(0);
    await expect(rows.nth(1).locator(".source-metadata")).toContainText("20 頁");
    await expect(rows.getByRole("link", { name: "預覽 PDF", exact: true })).toHaveCount(2);
    await expect(rows.nth(2).getByRole("status")).toHaveText("轉換失敗");
    const completedReads = reads;
    await page.clock.runFor(5_000);
    expect(reads).toBe(completedReads);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
      true,
    );
  });
}
