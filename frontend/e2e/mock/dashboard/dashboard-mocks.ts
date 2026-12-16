/**
 * 提供首頁、成就與個人檔案瀏覽器測試共用的資料與 API 模擬。
 *
 * 涵蓋情境：教材清單、學習工作階段、教材不可用狀態與首頁補充資料。
 * 測試環境：配合 learning-activity 測試資料，供 dashboard.spec.ts、achievements.spec.ts 與 profile.spec.ts 使用。
 */

import { expect, type Page } from "@playwright/test";
import type { MaterialLibraryItem, StudySessionLink } from "../../../src/api/contracts";
import { emptyCelebrationClaim } from "../../fixtures/learning-activity";

export const uuid = (seed: number) => `00000000-0000-4000-8000-${String(seed).padStart(12, "0")}`;

export const materialId = uuid(1);

export const runId = uuid(2);

export const sessionId = uuid(3);

export const learnerId = uuid(4);

export const revision = `knowledge-structure:sha256:${"a".repeat(64)}`;

export const longName =
  "資料結構與演算法：堆疊、佇列、遞迴與樹狀結構的概念整理及練習講義_" +
  "LongMaterialFilename".repeat(5) +
  ".pdf";

export const material: MaterialLibraryItem = {
  schema: "material-library-item/v1",
  material_id: materialId,
  source_artifact_id: uuid(6),
  display_name: longName,
  size_bytes: 100,
  created_at: "2026-09-12T00:00:00Z",
  latest_attempt: null,
  available_structures: [
    {
      run_id: runId,
      knowledge_structure_revision: revision,
      created_at: "2026-09-12T00:00:00Z",
      status: "succeeded",
    },
  ],
  study_sessions: [],
};

export const active: StudySessionLink = {
  study_session_id: sessionId,
  run_id: runId,
  knowledge_structure_revision: revision,
  status: "active",
  started_at: "2026-09-12T01:00:00Z",
  current_concept_id: null,
};

export const unavailable = {
  schema: "api-error/v1",
  request_id: learnerId,
  reason_code: "STORAGE_UNAVAILABLE",
  retryable: true,
  message: "Request could not be completed.",
};

export function withStudy(status: StudySessionLink["status"] = "active"): MaterialLibraryItem {
  return { ...material, study_sessions: [{ ...active, status }] };
}

export async function mockLibrary(page: Page, items: () => readonly MaterialLibraryItem[]) {
  await page.route("**/v1/materials/*/study-start", route => {
    const mid = new URL(route.request().url()).pathname.split("/")[3];
    const body = route.request().postDataJSON();
    const material = items().find(item => item.material_id === mid)!;
    const structure = material.available_structures.find(item => item.knowledge_structure_revision === body.knowledge_structure_revision)!;
    const stored = material.study_sessions.find(item => item.knowledge_structure_revision === body.knowledge_structure_revision && item.run_id === structure.run_id)!;
    return route.fulfill({ json: { schema: "study-start/v2", selected_set_id: null,
      session: { ...stored, schema: "study-session/v1", material_id: mid, deferred_concept_ids: [], event_watermark: 0,
        completed_at: stored.status === "completed" ? stored.started_at : null } } });
  });
  await page.route("**/v1/materials", (route) => {
    expect(route.request().method()).toBe("GET");
    return route.fulfill({ json: { schema: "material-library/v1", materials: items() } });
  });
}

export const mockDashboard = async ({ page }: { page: Page }) => {
  await page.route(/\/v[12]\//, (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/v1/learning-activity/celebrations/claim") {
      expect(route.request().method()).toBe("POST");
      return route.fulfill({ json: emptyCelebrationClaim });
    }
    if (path === "/v1/learning-goals") return route.fulfill({ json: { schema: "learning-goals/v1", today: "2026-10-24", goals: [] } });
    if (["/v1/session", "/v1/session/refresh"].includes(path)) {
      expect(route.request().method()).toBe(path.endsWith("/refresh") ? "POST" : "GET");
      return route.fulfill({ json: { schema: "learner-identity/v1", learner_id: learnerId } });
    }
    expect(route.request().method()).toBe("GET");
    if (path === "/v1/topics") return route.fulfill({ json: { topics: [] } });
    if (path === "/v1/source-capabilities")
      return route.fulfill({ json: { schema: "source-capabilities/v2", max_request_bytes: 104857600, max_images: 50, max_media_seconds: 7200, youtube: false, quality_notice: "PDF", formats: [] } });
    // 概念數、進度、概念卡與 Podcast 只是首頁補充資訊；讀不到時首頁仍須可用。
    return route.fulfill({
      status: 404,
      json: { ...unavailable, reason_code: "RESOURCE_NOT_FOUND", retryable: false },
    });
  });
  await mockLibrary(page, () => []);
};
