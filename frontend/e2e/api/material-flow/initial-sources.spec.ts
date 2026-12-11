/**
 * 驗證不同來源一起建立一份教材。
 *
 * 涵蓋情境：混合來源匯入、共同建立知識地圖、逐一回查證據的原始來源。
 * 測試環境：使用隔離的真 API 和測試資料。
 */

import { expect, test } from "@playwright/test";
import { loginToApi } from "../../fixtures/api-login";
import { readFileSync } from "node:fs";
import type {
  MaterialLibraryItem,
  KnowledgeStructureView,
  SourceListView,
} from "../../../src/api/contracts";

test.skip(
  process.env.STUDYDY_E2E_INITIAL_REAL !== "true",
  "Requires isolated API/database/worker fixture",
);

test("mixed sources build one map and resolve every evidence source", async ({ page }) => {
  await page.setViewportSize({ width: 1536, height: 844 });
  await loginToApi(page, "/login");
  await page.goto("/upload");
  const picker = page.getByLabel("選擇教材檔案", { exact: true });
  await expect(picker).toBeEnabled();
  await picker.setInputFiles([
    {
      name: "Initial.pdf",
      mimeType: "application/pdf",
      buffer: readFileSync(process.env.STUDYDY_E2E_INITIAL_PDF!),
    },
    {
      name: "Queue.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("A queue removes the first inserted element first.\n"),
    },
    {
      name: "Tree.md",
      mimeType: "text/markdown",
      buffer: Buffer.from("A binary tree consists of a root with left and right child nodes.\n"),
    },
  ]);
  await page.getByRole("button", { name: "上傳並確認來源", exact: true }).click();
  await expect(page).toHaveURL(/\/materials\/[0-9a-f-]+\/sources$/);
  const materialId = new URL(page.url()).pathname.split("/")[2];
  const start = page.getByRole("button", { name: "開始分析教材", exact: true });
  await expect(start).toBeEnabled({ timeout: 20000 });
  await page.reload();
  await expect(start).toBeEnabled();
  const before: MaterialLibraryItem = await (
    await page.request.get(`/v1/materials/${materialId}`)
  ).json();
  expect(before.latest_attempt).toBeNull();
  await page.getByRole("button", { name: "上移 Tree.md", exact: true }).click();
  await page.getByRole("button", { name: "上移 Tree.md", exact: true }).click();
  await expect(page.locator(".source-row").first()).toContainText("Tree.md");
  await start.click();
  await expect(page.getByRole("heading", { name: "教材整理完成", exact: true })).toBeVisible({
    timeout: 20000,
  });
  const after: MaterialLibraryItem = await (
    await page.request.get(`/v1/materials/${materialId}`)
  ).json();
  expect(after.source_count).toBe(3);
  expect(after.available_structures).toHaveLength(1);
  expect(after.head_revision).toBe(after.available_structures[0].knowledge_structure_revision);
  const listing: SourceListView = await (
    await page.request.get(`/v1/materials/${materialId}/sources`)
  ).json();
  expect(listing.sources).toHaveLength(3);
  expect(listing.sources.every((source) => source.included && source.status === "ready")).toBe(
    true,
  );
  await page.getByRole("button", { name: "開啟知識地圖，從第 1 站出發", exact: true }).click();
  const map: KnowledgeStructureView = await (
    await page.request.get(
      `/v1/materials/${materialId}/knowledge-structures/${encodeURIComponent(after.head_revision!)}`,
    )
  ).json();
  const evidenceItems = map.concepts.flatMap((concept) =>
    concept.claims.flatMap((claim) => claim.evidence),
  );
  const names = new Set<string>();
  const previewUrls = new Set<string>();
  for (const evidence of evidenceItems) {
    const expectedSource = listing.sources.find(
      (source) => source.source_id === evidence.source_id,
    )!;
    expect(expectedSource).toBeDefined();
    expect(evidence.source_name).toBe(expectedSource.original_name);
    expect(evidence.normalized_page).toBe(1);
    const response = await page.request.get(
      `${map.source_resolver}/${evidence.evidence_id}/source`,
    );
    expect(response.status()).toBe(200);
    const source = await response.json();
    names.add(source.original_name);
    expect(source.original_name).toBe(expectedSource.original_name);
    expect(source.normalized_page).toBe(evidence.normalized_page);
    expect(source.original_url).toBe(
      `/v1/artifacts/${expectedSource.original_artifact_id}/download`,
    );
    expect(source.preview_url).toBe(
      `/v1/artifacts/${expectedSource.normalized_artifact_id}#page=${evidence.normalized_page}`,
    );
    previewUrls.add(source.preview_url.split("#")[0]);
  }
  for (const url of previewUrls) {
    const preview = await page.request.get(url);
    expect(preview.status()).toBe(200);
    expect((await preview.body()).subarray(0, 4).toString()).toBe("%PDF");
  }
  expect([...names].sort()).toEqual(["Initial.pdf", "Queue.txt", "Tree.md"].sort());
  expect(
    evidenceItems.find((evidence) => evidence.page === 1)?.source_name,
  ).toBe("Tree.md");
});
