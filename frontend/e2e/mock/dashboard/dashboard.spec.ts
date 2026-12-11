/**
 * 驗證首頁教材島嶼、學習活動與成就。
 *
 * 涵蓋情境：教材狀態與接續入口、島嶼地圖操作、每日任務與目標、學習節奏、等級及徽章通知。
 * 測試環境：以 mock API 回應驅動前端。
 */

import { expect, test, type Page } from "@playwright/test";
import type { MaterialLibraryItem, StudySessionLink } from "../../../src/api/contracts";
import { goalSummary, goalView } from "../../fixtures/learning-goals";
import { emptyCelebrationClaim, learningActivity, learningRhythm } from "../../fixtures/learning-activity";

const uuid = (seed: number) => `00000000-0000-4000-8000-${String(seed).padStart(12, "0")}`;
const materialId = uuid(1);
const runId = uuid(2);
const sessionId = uuid(3);
const learnerId = uuid(4);
const revision = `knowledge-structure:sha256:${"a".repeat(64)}`;
const mapPath = `/materials/${materialId}/runs/${runId}/knowledge-structures/${encodeURIComponent(revision)}`;
const studyPath = `${mapPath}/study-sessions/${sessionId}`;
const longName =
  "資料結構與演算法：堆疊、佇列、遞迴與樹狀結構的概念整理及練習講義_" +
  "LongMaterialFilename".repeat(5) +
  ".pdf";
const material: MaterialLibraryItem = {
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
const active: StudySessionLink = {
  study_session_id: sessionId,
  run_id: runId,
  knowledge_structure_revision: revision,
  status: "active",
  started_at: "2026-09-12T01:00:00Z",
  current_concept_id: null,
};
const unavailable = {
  schema: "api-error/v1",
  request_id: learnerId,
  reason_code: "STORAGE_UNAVAILABLE",
  retryable: true,
  message: "Request could not be completed.",
};

function withStudy(status: StudySessionLink["status"] = "active"): MaterialLibraryItem {
  return { ...material, study_sessions: [{ ...active, status }] };
}

async function mockLibrary(page: Page, items: () => readonly MaterialLibraryItem[]) {
  await page.route("**/v1/materials/*/study-start", route => {
    const mid = new URL(route.request().url()).pathname.split("/")[3];
    const body = route.request().postDataJSON();
    const material = items().find(item => item.material_id === mid)!;
    const structure = material.available_structures.find(item => item.knowledge_structure_revision === body.knowledge_structure_revision)!;
    const stored = material.study_sessions.find(item => item.knowledge_structure_revision === body.knowledge_structure_revision && item.run_id === structure.run_id)!;
    return route.fulfill({ json: { schema: "study-start/v2", selected_set_id: null,
      session: { ...stored, schema: "study-session/v1", material_id: mid, deferred_concept_ids: [], no_safe_claim_ids: [], event_watermark: 0,
        completed_at: stored.status === "completed" ? stored.started_at : null } } });
  });
  await page.route("**/v1/materials", (route) => {
    expect(route.request().method()).toBe("GET");
    return route.fulfill({ json: { schema: "material-library/v1", materials: items() } });
  });
}

test.beforeEach(async ({ page }) => {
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
});

// 多份教材：每份都用長檔名，讓標籤撐到最大寬度；第一份學習中。
function manyMaterials(count: number): MaterialLibraryItem[] {
  return Array.from({ length: count }, (_, index) => ({
    ...(index === 0 ? withStudy() : material),
    material_id: uuid(100 + index),
    display_name: `第 ${index + 1} 份｜${longName}`,
    created_at: new Date(Date.UTC(2026, 8, 20 - index)).toISOString(),
  }));
}

// 「接續學習」區的按鈕以「動作：標題」為名，例如「繼續學習：有界重試策略」。
const quick = (page: Page) => page.getByRole("region", { name: "接續學習" });
const quickButton = (page: Page, action: string) => quick(page).getByRole("button", { name: new RegExp(`^${action}：`) });
// 全部徽章和規則平常收合；要看每一格徽章或規則表先按「看全部 N 個徽章和特別成就」展開。
const openAllBadges = (page: Page) => page.getByRole("button", { name: /^看全部 \d+ 個徽章和特別成就$/ }).click();
const islands = (page: Page) => page.locator(".map-island:not(.is-new)");
const mapView = (page: Page) => page.locator(".island-map-viewport").evaluate((element: HTMLElement) => ({
  x: parseFloat(element.style.getPropertyValue("--tx")),
  y: parseFloat(element.style.getPropertyValue("--ty")),
  k: parseFloat(element.style.getPropertyValue("--k")),
}));

for (const [state, items, action] of [
  ["empty", [], "上傳教材"],
  ["map", [material], "開啟知識地圖"],
  ["unpublished", [{ ...material, available_structures: [] }], null],
  ["active", [withStudy("active")], "繼續學習"],
  ["no_safe", [withStudy("no_safe")], "繼續學習"],
  ["completed", [withStudy("completed")], "查看學習成果"],
] as const) {
  test(`dashboard ${state} shows island status and the matching next step`, async ({ page }) => {
    await mockLibrary(page, () => items);
    await page.goto("/");
    await expect(page.locator(".island-map-viewport")).toHaveAttribute("aria-busy", "false");
    await expect(islands(page)).toHaveCount(items.length);
    // 地圖上永遠有「發現新島嶼」入口。
    await expect(page.locator(".map-island.is-new").getByRole("button", { name: /發現新島嶼/ })).toBeVisible();
    const foot = quick(page);
    if (!action) {
      await expect(foot.getByRole("button")).toHaveCount(0);
      await expect(page.getByRole("button", { name: new RegExp(`^${longName.slice(0, 10)}.*建立未完成`) })).toBeVisible();
      return;
    }
    await quickButton(page, action).focus();
    await page.keyboard.press("Enter");
    const expected = state === "empty" ? "/upload" : state === "map" ? mapPath : studyPath;
    await expect.poll(() => new URL(page.url()).pathname).toBe(expected);
  });
}

test("dashboard island opens the head knowledge map", async ({ page }) => {
  await mockLibrary(page, () => [withStudy("active")]);
  await page.goto("/");
  const island = islands(page);
  await island.getByRole("button", { name: `${longName}，學習中` }).click();
  await expect.poll(() => new URL(page.url()).pathname).toBe(mapPath);
});

for (const [width, height] of [[2560, 1440], [1536, 1024], [1366, 768], [1024, 768], [390, 844], [320, 844]]) {
  test(`dashboard long filename fits without page overflow at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await mockLibrary(page, () => [withStudy()]);
    await page.route("**/v1/learning-activity", (route) => route.fulfill({ json: learningActivity({}) }));
    await page.goto("/");
    await expect(quickButton(page, "繼續學習")).toBeVisible();
    const flag = page.locator(".map-island .island-flag-text b");
    await expect(flag).toHaveText(longName);
    expect(await flag.evaluate((element) => element.getBoundingClientRect().width)).toBeLessThanOrEqual(221);
    const map = (await page.locator(".archipelago").boundingBox())!;
    const side = (await page.locator(".dashboard-side").boundingBox())!;
    if (width > 1200) {
      expect(side.x).toBeGreaterThanOrEqual(map.x + map.width + 20);
      expect(Math.abs(map.y - side.y)).toBeLessThan(2);
      // 寬螢幕：多出的寬度給地圖，右欄維持窄欄。
      if (width >= 2560) {
        expect(side.width).toBeLessThanOrEqual(400);
        expect(map.width).toBeGreaterThan(side.width * 3);
      }
    } else if (width > 720) {
      // 平板排成一欄：接續學習與今天的小事排在地圖前，「繼續」不用捲過整張地圖。
      expect(map.y).toBeGreaterThanOrEqual(side.y + side.height);
    } else expect(side.y).toBeGreaterThanOrEqual(map.y + map.height);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
}

test("dashboard loading keeps the map busy until the library arrives", async ({ page }) => {
  let release!: () => void;
  const pending = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/v1/materials", async (route) => {
    await pending;
    await route.fulfill({ json: { schema: "material-library/v1", materials: [material] } });
  });
  await page.goto("/");
  const map = page.locator(".island-map-viewport");
  await expect(map).toHaveAttribute("aria-busy", "true");
  await expect(page.locator(".island-map-skeleton")).toBeVisible();
  await expect(page.getByRole("link", { name: "新增教材", exact: true })).toBeVisible();
  release();
  await expect(map).toHaveAttribute("aria-busy", "false");
  await expect(page.locator(".archipelago-head span")).toHaveText("1 份教材");
  await expect(islands(page)).toHaveCount(1);
});

test("dashboard read failure keeps actions and recovers without reload", async ({ page }) => {
  await page.route(
    "**/v1/materials",
    (route) => route.fulfill({ status: 503, json: unavailable }),
    { times: 1 },
  );
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("歡迎回來！今天想探索哪座島？");
  await expect(page.getByRole("alert")).toContainText("資料服務暫時無法使用");
  await expect(page.locator(".island-map")).toHaveCount(0);
  await expect(page.getByRole("link", { name: "新增教材", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "重新讀取", exact: true }).click();
  await expect(page.locator(".archipelago-head span")).toHaveText("0 份教材");
  await expect(page.getByRole("alert")).toHaveCount(0);
  await page
    .getByRole("navigation", { name: "主要導覽" })
    .getByRole("link", { name: "我的群島", exact: true })
    .click();
  await expect(page).toHaveURL(/\/materials$/);
  await expect(page.getByRole("region", { name: "空教材引導" })).toBeVisible();
});

test("dashboard prefers active study over newer completion and ignores mismatched run or revision", async ({
  page,
}) => {
  const secondId = uuid(5);
  let items: MaterialLibraryItem[] = [
    {
      ...withStudy("completed"),
      display_name: "Calculus.pdf",
      study_sessions: [{ ...active, status: "completed", started_at: "2026-09-14T00:00:00Z" }],
    },
    { ...withStudy("no_safe"), material_id: secondId, display_name: "Linear Algebra.pdf" },
    {
      ...material,
      material_id: uuid(11),
      display_name: "Probability.pdf",
      study_sessions: [
        {
          ...active,
          knowledge_structure_revision: `knowledge-structure:sha256:${"b".repeat(64)}`,
          started_at: "2026-09-15T00:00:00Z",
        },
        { ...active, run_id: secondId, started_at: "2026-09-16T00:00:00Z" },
      ],
    },
  ];
  await mockLibrary(page, () => items);
  await page.goto("/");
  await quick(page).getByRole("button", { name: "繼續學習：Linear Algebra.pdf", exact: true }).click();
  await expect
    .poll(() => new URL(page.url()).pathname)
    .toBe(studyPath.replace(materialId, secondId));
  items = items.filter((item) => item.material_id !== secondId);
  await page.goto("/");
  await expect(quick(page).getByRole("button", { name: "查看學習成果：Calculus.pdf", exact: true })).toBeVisible();
  items = items.filter((item) => item.display_name !== "Calculus.pdf");
  await page.reload();
  await expect(islands(page)).toHaveCount(1);
  await expect(quickButton(page, "繼續學習")).toHaveCount(0);
  await expect(quickButton(page, "開啟知識地圖")).toBeVisible();
});

test("dashboard uses each material's head study", async ({ page }) => {
  const headRevision = `knowledge-structure:sha256:${"b".repeat(64)}`;
  const headRunId = uuid(7);
  const headSession = {
    ...active,
    study_session_id: uuid(8),
    run_id: headRunId,
    knowledge_structure_revision: headRevision,
  };
  await mockLibrary(page, () => [
    {
      ...material,
      head_revision: headRevision,
      available_structures: [
        material.available_structures[0],
        { ...material.available_structures[0], run_id: headRunId, knowledge_structure_revision: headRevision },
      ],
      study_sessions: [
        active,
        { ...headSession, study_session_id: uuid(9), run_id: runId },
        headSession,
        { ...headSession, study_session_id: uuid(10) },
      ],
    },
  ]);
  await page.goto("/");
  await expect(page.getByRole("navigation", { name: "主要導覽" }).getByRole("link")).toHaveText([
    "首頁",
    "我的群島",
    "翻卡片",
    "Podcast",
    "成就",
    "新增教材",
    "個人檔案與設定",
  ]);
  await quickButton(page, "繼續學習").click();
  await expect
    .poll(() => new URL(page.url()).pathname)
    .toBe(
      `/materials/${materialId}/runs/${headRunId}/knowledge-structures/${encodeURIComponent(headRevision)}/study-sessions/${headSession.study_session_id}`,
    );
});

test("home shows the level and streak under the greeting; achievements and reviews have their own pages", async ({ page }) => {
  await mockLibrary(page, () => [withStudy()]);
  await page.route("**/v1/learning-activity", (route) => route.fulfill({ json: learningActivity({
    total: 245, level: [2, 145, 150], streak: 2,
    quests: [{ kind: "mark_cards", progress: 0, target: 5, done: false }],
  }) }));
  await page.goto("/");
  await expect(page.getByRole("region", { name: "今天的小事" })).toBeVisible();
  // 等級與連續天數只在首頁問候下方；徽章、學習節奏、學習總覽、Podcast 與概念卡複習都不在首頁。
  for (const name of ["第 2 級", "成就總覽", "學習節奏", "學習總覽", "Podcast", "概念卡複習"])
    await expect(page.getByRole("region", { name, exact: true })).toHaveCount(0);
  await expect(page.locator(".dashboard-greeting button", { hasText: "第 2 級" })).toHaveCount(0);
  await expect(page.locator(".dashboard-greeting")).toContainText("連續 2 天 · 第 2 級");
  await page.getByRole("navigation", { name: "主要導覽" }).getByRole("link", { name: "成就", exact: true }).click();
  await expect(page).toHaveURL(/\/achievements$/);
  await expect(page.getByRole("region", { name: "第 2 級" })).toBeVisible();
  await page.goto("/");
  await page.getByRole("button", { name: "去標記：標記 5 張概念卡" }).click();
  await expect(page).toHaveURL(/\/concept-cards$/);
});

test("quick access resumes the most recently listened podcast that is not finished", async ({ page }) => {
  await mockLibrary(page, () => [withStudy()]);
  const podcast = (seed: number, name: string) => ({
    podcast_id: uuid(seed), material_id: materialId, material_name: longName, knowledge_structure_revision: revision,
    name, delivery: "solo", video_enabled: false, concept_ids: [`concept:sha256:${"b".repeat(64)}`], status: "ready", error_code: null,
    version: 1, created_at: "2026-09-12T00:00:00Z", episode_count: 2, completed_episodes: 2, duration_seconds: 600, is_current_revision: true,
  });
  // 30 號最新但兩集都聽完；31 號是聽到一半中最新的；32 號較舊。
  const progress: Record<string, unknown> = {
    [uuid(30)]: { current: { episode_index: 1, position_seconds: 90, updated_at: "2026-10-23T09:00:00Z" },
      episodes: [{ episode_index: 0, position_seconds: 300, completed: true }, { episode_index: 1, position_seconds: 400, completed: true }] },
    [uuid(31)]: { current: { episode_index: 1, position_seconds: 125, updated_at: "2026-10-22T09:00:00Z" },
      episodes: [{ episode_index: 0, position_seconds: 300, completed: true }, { episode_index: 1, position_seconds: 125, completed: false }] },
    [uuid(32)]: { current: { episode_index: 0, position_seconds: 10, updated_at: "2026-10-21T09:00:00Z" }, episodes: [] },
  };
  await page.route("**/v1/podcasts", (route) => route.fulfill({ json: { schema: "podcast-list/v1",
    podcasts: [podcast(30, "聽完的"), podcast(31, "聽到一半"), podcast(32, "較舊的")] } }));
  await page.route("**/v1/podcasts/*/progress", (route) => {
    const id = new URL(route.request().url()).pathname.split("/").at(-2)!;
    return route.fulfill({ json: { schema: "podcast-progress/v1", podcast_id: id, credited_seconds: 0, ...progress[id] as object } });
  });
  await page.goto("/");
  const resume = quick(page).getByRole("button", { name: /繼續收聽/ });
  await expect(resume).toContainText("聽到一半");
  await expect(resume).toContainText("第 2 集 · 停在 2:05");
  await resume.click();
  await expect.poll(() => new URL(page.url()).pathname).toBe(`/materials/${materialId}/podcasts/${uuid(31)}`);
});

test("home shows the material count without page totals or a date line", async ({ page }) => {
  await mockLibrary(page, () => [withStudy(), { ...material, material_id: uuid(7), latest_attempt: null }]);
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("歡迎回來！今天想探索哪座島？");
  await expect(page.locator(".archipelago-head span")).toHaveText("2 份教材");
  await expect(page.locator(".dashboard-greeting .eyebrow")).toHaveCount(0);
});

test("profile rhythm switches periods and pages back through earlier records", async ({ page }) => {
  const requests: string[] = [];
  await page.route("**/v1/learning-activity/rhythm?*", (route) => {
    const url = new URL(route.request().url());
    requests.push(url.search);
    const period = url.searchParams.get("period") as "week" | "month" | "quarter" | "year";
    const offset = Number(url.searchParams.get("offset"));
    return route.fulfill({ json: learningRhythm({ period, offset, streak: 3, firstDay: "2026-09-02", days: {
      "2026-09-02": { answers: 4, correct: 4, active: true },
      "2026-10-19": { answers: 2, correct: 1, active: true }, "2026-10-20": { listened_seconds: 59 },
      "2026-10-21": { answers: 5, correct: 4, card_reviews: 6, listened_seconds: 600, active: true },
    } }) });
  });
  await page.goto("/profile");
  const rhythm = page.getByRole("region", { name: "學習節奏" });
  await expect(rhythm.getByText("連續 3 天")).toBeVisible();
  await expect(rhythm.getByRole("button", { name: "週", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(rhythm.locator(".rhythm-pager b")).toHaveText("2026/10/19 – 10/25");
  const bars = rhythm.locator(".rhythm-bars button");
  await expect(bars).toHaveCount(7);
  await expect(rhythm.getByRole("button", { name: "星期三 10/21（今天）：作答 5 題，答對 4 題，標記 6 張卡，收聽 10 分鐘" })).toHaveClass(/is-today/);
  // 收聽不滿 1 分鐘不顯示分鐘數，也不算當天活躍。
  await expect(rhythm.getByRole("button", { name: "星期二 10/20：沒有學習紀錄" })).not.toHaveClass(/is-active/);
  await expect(rhythm.getByRole("button", { name: "星期四 10/22：尚未到" })).toHaveClass(/is-future/);
  await expect(rhythm.locator(".rhythm-summary")).toHaveText("這段期間作答 7 題（答對率 71%） · 標記 6 張卡 · 收聽 10 分鐘 · 學習 2 天");
  // 一格一根長條，高度是合計學習量（5 題＋6 張＋10 分鐘 = 21 為滿格，10/19 的 2 題約 10%）。
  const fullDay = rhythm.getByRole("button", { name: /^星期三 10\/21/ });
  await expect(fullDay.locator(".rhythm-bar i")).toHaveAttribute("style", "height: 100%;");
  await expect(rhythm.getByRole("button", { name: /^星期一 10\/19/ }).locator(".rhythm-bar i")).toHaveAttribute("style", /height: 9\.5\d*%;/);
  // 按長條在摘要列看細節，再按一次回到區間摘要。
  await fullDay.click();
  await expect(fullDay).toHaveAttribute("aria-pressed", "true");
  await expect(rhythm.locator(".rhythm-summary")).toHaveText("星期三 10/21（今天）：作答 5 題，答對 4 題，標記 6 張卡，收聽 10 分鐘");
  await fullDay.click();
  await expect(rhythm.locator(".rhythm-summary")).toHaveText("這段期間作答 7 題（答對率 71%） · 標記 6 張卡 · 收聽 10 分鐘 · 學習 2 天");
  await expect(rhythm.locator(".rhythm-legend")).toHaveCount(0);
  await expect(rhythm.getByRole("button", { name: "下一個週" })).toBeDisabled();
  // 往前翻到最早紀錄所在的那一頁就停。
  await rhythm.getByRole("button", { name: "上一個週" }).click();
  await expect(rhythm.locator(".rhythm-pager b")).toHaveText("2026/10/12 – 10/18");
  await expect(rhythm.locator(".rhythm-summary")).toHaveText("這段期間沒有學習紀錄。");
  await rhythm.getByRole("button", { name: "回到本週" }).click();
  await expect(rhythm.locator(".rhythm-pager b")).toHaveText("2026/10/19 – 10/25");
  // 月：每天一條；往前一個月就是最早紀錄所在的月，不能再往前。
  await rhythm.getByRole("button", { name: "月", exact: true }).click();
  await expect(rhythm.locator(".rhythm-pager b")).toHaveText("2026 年 10 月");
  await expect(bars).toHaveCount(31);
  await rhythm.getByRole("button", { name: "上一個月" }).click();
  await expect(rhythm.locator(".rhythm-pager b")).toHaveText("2026 年 9 月");
  await expect(rhythm.getByRole("button", { name: "9/2（週三）：作答 4 題，答對 4 題" })).toHaveClass(/is-active/);
  await expect(rhythm.getByRole("button", { name: "上一個月" })).toBeDisabled();
  // 近 3 個月：13 週的每週彙總。
  await rhythm.getByRole("button", { name: "近 3 個月" }).click();
  await expect(bars).toHaveCount(13);
  await expect(rhythm.getByRole("button", { name: "10/19–10/25 這週：作答 7 題，答對 5 題，標記 6 張卡，收聽 10 分鐘，學習 2 天" })).toHaveClass(/is-today/);
  // 近一年：52 週依自然月分組，一個月一根（頭尾月份只含部分天數）。
  await rhythm.getByRole("button", { name: "近一年" }).click();
  await expect(bars).toHaveCount(13);
  await expect(rhythm.getByRole("button", { name: "2026 年 10 月：作答 7 題，答對 5 題，標記 6 張卡，收聽 10 分鐘，學習 2 天" })).toHaveClass(/is-today/);
  await expect(rhythm.getByRole("button", { name: "2026 年 9 月：作答 4 題，答對 4 題，學習 1 天" })).toHaveClass(/is-active/);
  expect(requests).toEqual(["?period=week&offset=0", "?period=week&offset=1", "?period=week&offset=0", "?period=month&offset=0",
    "?period=month&offset=1", "?period=quarter&offset=0", "?period=year&offset=0"]);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("profile rhythm does not page from a stale range after a failed read", async ({ page }) => {
  let fail = false;
  await page.route("**/v1/learning-activity/rhythm?*", (route) => {
    const url = new URL(route.request().url());
    if (fail) return route.fulfill({ status: 503, json: { schema: "api-error/v1", request_id: "rhythm", reason_code: "STORAGE_UNAVAILABLE", retryable: true, message: "Retry" } });
    return route.fulfill({ json: learningRhythm({ period: "week", offset: Number(url.searchParams.get("offset")), firstDay: "2026-09-02", days: {} }) });
  });
  await page.goto("/profile");
  const rhythm = page.getByRole("region", { name: "學習節奏" });
  await expect(rhythm.locator(".rhythm-pager b")).toHaveText("2026/10/19 – 10/25");
  fail = true;
  await rhythm.getByRole("button", { name: "上一個週" }).click();
  await expect(rhythm.getByRole("alert")).toContainText("無法讀取學習節奏");
  // 失敗的是上一週，頁碼列不能還停在本週，也不能依本週的資料繼續翻。
  await expect(rhythm.locator(".rhythm-pager b")).toHaveText("—");
  await expect(rhythm.getByRole("button", { name: "上一個週" })).toBeDisabled();
  await expect(rhythm.getByRole("button", { name: "下一個週" })).toBeDisabled();
  await expect(rhythm.getByRole("button", { name: "回到本週" })).toBeDisabled();
  fail = false;
  await rhythm.getByRole("button", { name: "重新讀取" }).click();
  await expect(rhythm.locator(".rhythm-pager b")).toHaveText("2026/10/12 – 10/18");
  await expect(rhythm.getByRole("button", { name: "上一個週" })).toBeEnabled();
  await expect(rhythm.getByRole("button", { name: "下一個週" })).toBeEnabled();
});

test("profile keeps devices in their own card and fits a wide window without scrolling", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await mockLibrary(page, () => [withStudy()]);
  await page.route("**/v1/learning-activity", (route) => route.fulfill({ json: learningActivity({ total: 245, level: [2, 145, 150] }) }));
  await page.route("**/v1/learning-activity/rhythm?*", (route) => route.fulfill({ json: learningRhythm({}) }));
  const now = Date.now();
  await page.route("**/v1/account/sessions", (route) => route.fulfill({ json: { schema: "account-sessions/v2", sessions: [
    { session_id: "11111111-1111-4111-8111-111111111111", device_label: "Chrome · Windows", created_at: new Date(now - 864e5).toISOString(), last_used_at: new Date(now).toISOString(), current: true },
    { session_id: "22222222-2222-4222-8222-222222222222", device_label: "Safari · iPhone", created_at: new Date(now - 3 * 864e5).toISOString(), last_used_at: new Date(now - 2 * 36e5).toISOString(), current: false },
  ] } }));
  await page.goto("/profile");
  const devices = page.getByRole("region", { name: "登入裝置" });
  await expect(devices.getByRole("listitem")).toHaveText([/Chrome · Windows這個裝置/, /Safari · iPhone最後使用 2 小時前/]);
  const settings = page.getByRole("region", { name: "帳號設定" });
  await expect(settings.getByRole("heading", { level: 3 })).toHaveText(["個人名稱", "修改密碼", "音效"]);
  await expect(settings.getByRole("region", { name: "登入裝置" })).toHaveCount(0);
  // 名稱下方不再有等級／XP 摘要；登出在名稱旁。
  await expect(page.locator(".profile-head")).not.toContainText("XP");
  await expect(page.locator(".profile-head").getByRole("button", { name: "登出", exact: true })).toBeVisible();
  // 寬螢幕：左欄由上而下為總覽、節奏、登入裝置，帳號設定在右欄；整頁不捲動。
  const box = async (name: string) => (await page.getByRole("region", { name, exact: true }).boundingBox())!;
  const [overview, rhythm, device, account] = [await box("學習總覽"), await box("學習節奏"), await box("登入裝置"), await box("帳號設定")];
  expect(overview.y).toBeLessThan(rhythm.y);
  expect(rhythm.y).toBeLessThan(device.y);
  expect(account.x).toBeGreaterThan(device.x + device.width);
  expect(await page.evaluate(() => document.documentElement.scrollHeight - innerHeight)).toBeLessThanOrEqual(0);
  // 窄螢幕：帳號設定排在節奏之後、登入裝置之前，跳轉按鈕可直接到帳號設定。
  await page.setViewportSize({ width: 390, height: 844 });
  const [narrowRhythm, narrowAccount, narrowDevice] = [await box("學習節奏"), await box("帳號設定"), await box("登入裝置")];
  expect(narrowRhythm.y).toBeLessThan(narrowAccount.y);
  expect(narrowAccount.y).toBeLessThan(narrowDevice.y);
  await page.getByRole("button", { name: "帳號設定" }).click();
  await expect(page.locator("#account-settings-title")).toBeInViewport();
});

test("achievements level card, XP rules and profile overview show real numbers without inventing any", async ({ page }) => {
  await mockLibrary(page, () => [withStudy(), { ...material, material_id: uuid(7) }]);
  await page.route("**/v1/learning-activity", (route) => route.fulfill({ json: learningActivity({
    streak: 4, total: 245, todayXp: 32, level: [2, 145, 200],
    sources: { answers: 145, concepts: 30, cards: 20, podcast: 15, goals: 15, difficulties: 20 },
  }) }));
  await page.goto("/");
  await expect(page.locator(".dashboard-greeting")).toContainText("連續 4 天 · 第 2 級");
  await page.getByRole("navigation", { name: "主要導覽" }).getByRole("link", { name: "成就", exact: true }).click();
  await expect(page).toHaveURL(/\/achievements$/);
  const level = page.getByRole("region", { name: "第 2 級" });
  await expect(level.getByText("累計 245 XP · 今天 +32")).toBeVisible();
  await expect(level.getByRole("progressbar", { name: "第 2 級經驗值" })).toHaveAttribute("aria-valuetext", "145 / 200 XP");
  await expect(level.getByText("再 55 XP 升到第 3 級")).toBeVisible();
  // 經驗值說明在「全部徽章和規則」裡，列出每種來源的規則與已獲得的 XP。
  await openAllBadges(page);
  const rules = page.getByRole("region", { name: "經驗值怎麼算" });
  const sources = rules.locator(".xp-sources > li");
  await expect(sources).toHaveCount(6);
  await expect(sources.filter({ hasText: "作答" })).toContainText(/\+10答對\+3答錯145已獲得/);
  await expect(sources.filter({ hasText: "收聽 Podcast" })).toContainText("每天最多 +60");
  await expect(sources.filter({ hasText: "目標與關卡" })).toContainText(/\+15每關\+50準時達標15已獲得/);
  // 來源比例長條依實際 XP 分段，沒有 XP 的來源不畫。
  await expect(rules.getByRole("img")).toHaveAttribute("aria-label", "作答 145 XP、完成概念 30 XP、標記概念卡 20 XP、收聽 Podcast 15 XP、目標與關卡 15 XP、克服難點 20 XP");
  await expect(rules.locator(".xp-mix-bar > i")).toHaveCount(6);
  await page.getByRole("navigation", { name: "主要導覽" }).getByRole("link", { name: "個人檔案與設定" }).click();
  await expect(page).toHaveURL(/\/profile$/);
  await expect(page.getByRole("region", { name: "第 2 級" })).toHaveCount(0);
  const stats = page.getByRole("region", { name: "學習總覽" }).locator(".profile-stat-list");
  await expect(stats).toHaveAttribute("aria-busy", "false");
  await expect(stats.locator("small")).toHaveText(["份教材", "學習中", "已點亮概念", "累計作答", "答對率"]);
  // 概念進度摘要讀不到時只算得出 0 個已完成概念；沒有作答時答對率顯示「—」。
  await expect(stats.locator("strong")).toHaveText(["2", "1", "0", "0", "—"]);
  await expect(stats.locator("button, a, [role=button], [tabindex]")).toHaveCount(0);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("achievements show this week's XP per day, the three closest badges and one card per badge series", async ({ page }) => {
  await page.route("**/v1/learning-activity", (route) => route.fulfill({ json: learningActivity({
    level: [6, 20, 200], total: 1228, todayXp: 40,
    badges: {
      first_answer: { earned_on: "2026-10-16" }, answers_100: { earned_on: "2026-10-18" }, answers_300: { progress: 240 }, streak_3: { earned: true }, streak_7: { progress: 3 }, concepts_25: { progress: 5 },
      first_export: { earned: true }, export_kinds_4: { earned: true },
    },
  }) }));
  await page.route("**/v1/learning-activity/rhythm?*", (route) => route.fulfill({ json: learningRhythm({
    period: "week", today: "2026-10-21", days: { "2026-10-19": { xp: 20 }, "2026-10-21": { xp: 40 } },
  }) }));
  await page.goto("/achievements");
  // 這週 XP：標題是七天的合計，每天一根長條，今天標示出來。
  const week = page.getByRole("region", { name: "這週拿到 60 XP" });
  await expect(week.getByRole("listitem")).toHaveCount(7);
  await expect(week.getByRole("listitem", { name: "週一：20 XP" })).toBeVisible();
  await expect(week.getByRole("listitem", { name: "週三（今天）：40 XP" })).toBeVisible();
  await expect(week.getByRole("listitem", { name: "週日：0 XP" })).toBeVisible();
  // 快拿到了：每個系列只取下一層，依進度比例由高到低取三個，寫出下一層名稱、目前數字和要做什麼。
  const near = page.getByRole("region", { name: "快拿到了" }).getByRole("listitem");
  await expect(near).toHaveCount(3);
  await expect(near.nth(0)).toContainText("作答：題海航行者（金）240 / 300 題");
  await expect(near.nth(0)).toContainText("再答 60 題");
  await expect(near.nth(0).getByRole("progressbar")).toHaveAttribute("aria-valuetext", "240 / 300 題");
  await expect(near.nth(1)).toContainText("等級：資深航海士（銀）");
  await expect(near.nth(1)).toContainText("升到第 10 級");
  await expect(near.nth(2)).toContainText("連續學習：一週全勤（銀）");
  await expect(near.nth(2)).toContainText("連續 7 天都學一點");
  // 系列卡牆：15 個有多層的系列分在 5 區，沒有舊的階梯表格。
  await expect(page.getByRole("region", { name: "徽章階梯" })).toHaveCount(0);
  const groups = page.locator(".badge-series-group");
  await expect(groups.locator("h2")).toHaveText(["答題", "學習進度", "複習與筆記", "Podcast", "學習習慣"]);
  await expect(page.locator(".badge-series-card")).toHaveCount(15);
  const group = (name: string) => page.getByRole("region", { name, exact: true });
  await expect(group("答題").locator(".badge-series-title")).toHaveText(["作答", "題組完成", "零失誤題組", "克服難點"]);
  await expect(group("學習進度").locator(".badge-series-title")).toHaveText(["概念完成", "教材完成", "目標與關卡"]);
  await expect(group("複習與筆記").locator(".badge-series-title")).toHaveText(["概念卡標記", "個人註記", "匯出與整理"]);
  await expect(group("Podcast").locator(".badge-series-title")).toHaveText(["Podcast 收聽", "Podcast 聽完"]);
  await expect(group("學習習慣").locator(".badge-series-title")).toHaveText(["連續學習", "學習天數", "等級"]);
  // 區名旁是這一區拿到的層數合計。
  await expect(group("答題")).toContainText("已拿到 2 / 16 層");
  const card = (title: string) => page.locator(".badge-series-card").filter({ has: page.locator(".badge-series-title", { hasText: new RegExp(`^${title}$`) }) });
  // 拿到幾層：目前那一層的名稱、層數小橫條（報讀文字）、到下一層的進度與要做什麼。
  const answers = card("作答");
  await expect(answers.locator(".badge-series-have")).toHaveText("百題挑戰");
  await expect(answers.getByRole("img", { name: "拿到 2 / 共 5 層" })).toBeVisible();
  await expect(answers.getByRole("progressbar")).toHaveAttribute("aria-valuetext", "240 / 300 題");
  await expect(answers.locator(".badge-series-goal")).toHaveText("再答 60 題240 / 300 題");
  await expect(answers.locator(".badge-series-next")).toHaveText("下一層：題海航行者（金）");
  // 一層都沒拿到：寫「還沒拿到」，進度與句子對第一層。
  const concepts = card("概念完成");
  await expect(concepts.locator(".badge-series-have")).toHaveText("還沒拿到");
  await expect(concepts.getByRole("img", { name: "拿到 0 / 共 5 層" })).toBeVisible();
  await expect(concepts.locator(".badge-series-goal")).toHaveText("再完成 1 個概念0 / 1 個");
  await expect(concepts.locator(".badge-series-next")).toHaveText("下一層：點亮概念（銅）");
  // 整個系列拿完：進度條滿格，不再有下一層。
  const exports = card("匯出與整理");
  await expect(exports.locator(".badge-series-have")).toHaveText("整理收藏家");
  await expect(exports.locator(".badge-series-goal")).toHaveText("這個系列全部拿到了");
  await expect(exports.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "1");
  await expect(exports.getByRole("progressbar")).toHaveAttribute("aria-valuemax", "1");
  await expect(exports.locator(".badge-series-next")).toHaveCount(0);
  // 入口按鈕的 N 和總覽同一個計數（不含尚未揭曉的隱藏徽章）。
  const entry = page.getByRole("button", { name: /^看全部 \d+ 個徽章和特別成就$/ });
  const count = (await entry.innerText()).match(/\d+/)![0];
  await entry.click();
  await expect(page.getByRole("region", { name: "成就總覽" }).locator(":scope > header .badge-count")).toHaveText(new RegExp(` / ${count}$`));
  // 經驗值規則沒有「大約幾站」的換算。
  await expect(page.getByText("大約是")).toHaveCount(0);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("profile overview shows dashes when the library cannot be read", async ({ page }) => {
  await page.route("**/v1/materials", (route) => route.fulfill({ status: 503, json: unavailable }));
  await page.route("**/v1/learning-activity", (route) => route.fulfill({ json: learningActivity({ answers: [10, 7] }) }));
  await page.goto("/profile");
  const stats = page.getByRole("region", { name: "學習總覽" }).locator(".profile-stat-list strong");
  // 作答數與答對率來自學習活動，不受教材清單失敗影響。
  await expect(stats).toHaveText(["—", "—", "—", "10", "70%"]);
});

test("today quests show done state and open the matching place", async ({ page }) => {
  await mockLibrary(page, () => [withStudy()]);
  const podcastId = uuid(9);
  await page.route("**/v1/learning-activity", (route) => route.fulfill({ json: learningActivity({
    quests: [
      { kind: "mark_cards", progress: 2, target: 5, done: false },
      { kind: "continue_study", progress: 0, target: 1, done: false, material_id: materialId, study_session_id: sessionId },
      { kind: "finish_podcast_episode", progress: 1, target: 1, done: true, material_id: materialId, podcast_id: podcastId, episode_index: 0 },
    ],
  }) }));
  await page.goto("/");
  const quests = page.getByRole("region", { name: "今天的小事" });
  await expect(quests.getByText("1 / 3")).toBeVisible();
  await expect(quests.getByRole("listitem")).toHaveText([/標記 5 張概念卡2\/5/, /完成題組作答0\/1/, /聽完 1 集 Podcast1\/1/]);
  // 每列保留進度與入口，完成後仍可回到對應內容。
  await expect(quests.getByRole("button")).toHaveCount(3);
  await quests.getByRole("button", { name: "繼續學習：完成 1 次題組作答" }).click();
  await expect.poll(() => new URL(page.url()).pathname).toBe(studyPath);
});

test("server-claimed level-up plays once across two browser contexts", async ({ page, browser }) => {
  let available = true;
  let claims = 0;
  const activity = learningActivity({ total: 320, level: [3, 20, 300] });
  const claim = async (route: import("@playwright/test").Route) => {
    expect(route.request().method()).toBe("POST");
    expect(route.request().postDataJSON()).toEqual({ schema: "celebration-claim/v1" });
    claims++;
    const level = available ? 3 : null;
    available = false;
    await route.fulfill({ json: { ...emptyCelebrationClaim, level } });
  };
  const other = await browser.newContext();
  const second = await other.newPage();
  await second.route(/\/v[12]\//, route => {
    const path = new URL(route.request().url()).pathname;
    if (["/v1/session", "/v1/session/refresh"].includes(path)) return route.fulfill({ json: { schema: "learner-identity/v1", learner_id: learnerId } });
    if (path === "/v1/materials") return route.fulfill({ json: { schema: "material-library/v1", materials: [] } });
    if (path === "/v1/topics") return route.fulfill({ json: { topics: [] } });
    return route.fulfill({ status: 404, json: unavailable });
  });
  for (const target of [page, second]) {
    await target.route("**/v1/learning-activity", route => route.fulfill({ json: activity }));
    await target.route("**/v1/learning-activity/celebrations/claim", claim);
    await target.emulateMedia({ reducedMotion: "reduce" });
  }
  await Promise.all([page.goto("/"), second.goto("/")]);
  await expect.poll(() => claims).toBe(2);
  await expect.poll(async () => (await page.getByRole("dialog").count()) + (await second.getByRole("dialog").count())).toBe(1);
  const winner = await page.getByRole("dialog").count() ? page : second;
  const celebration = winner.getByRole("dialog", { name: "升級了！第 3 級" });
  await expect(celebration).toHaveAttribute("aria-modal", "true");
  await expect(celebration.getByRole("button", { name: "太好了" })).toBeFocused();
  await expect(winner.locator(".level-up-card")).toHaveCSS("animation-name", "none");
  await celebration.getByRole("button", { name: "太好了" }).click();
  await winner.reload();
  await expect.poll(() => claims).toBe(3);
  await expect(winner.locator(".dashboard-standing")).toBeVisible();
  await expect(winner.getByRole("dialog")).toHaveCount(0);
  await other.close();
});

test("achievements list earned badges above unearned ones, one cell per badge", async ({ page }) => {
  await page.route("**/v1/learning-activity", (route) => route.fulfill({ json: learningActivity({
    level: [6, 0, 600],
    badges: {
      first_answer: { earned_on: "2026-10-16" }, answers_100: { earned_on: "2026-10-18" }, answers_300: { progress: 124 }, answers_1000: { progress: 124 }, answers_5000: { progress: 124 },
      streak_3: { earned: true }, concepts_25: { progress: 3 },
      // 前端不認得的代號不顯示，也不算進數量。
      future_badge: { earned_on: "2026-10-20" },
    },
  }) }));
  await page.goto("/achievements");
  await openAllBadges(page);
  const wall = page.getByRole("region", { name: "成就總覽" });
  // 已取得：作答 2 層、連續 1 層與第 6 級的等級 I；分母是 103 個成就扣掉成就鏈尚未揭曉的 5 步。
  await expect(wall.locator(":scope > header .badge-count")).toHaveText("4 / 98");
  await expect(wall).not.toContainText("future_badge");
  const earned = page.getByRole("region", { name: "已取得" }).locator(".badge-cell");
  await expect(earned).toHaveCount(4);
  await expect(earned.locator("b")).toHaveText([/初次作答/, /百題挑戰/, /三日不間斷/, /進階探險家/]);
  // 系列名稱與層級是格內小字；已取得的格子顯示條件與日期。
  await expect(earned.filter({ hasText: "百題挑戰" })).toContainText(/作答 · 銀・II.*累計作答 100 題.*2026\/10\/18 取得/);
  await expect(earned.filter({ hasText: "三日不間斷" })).toContainText("已取得");
  const locked = page.getByRole("region", { name: "未取得" });
  await expect(locked.locator(":scope > header .badge-count")).toHaveText("94");
  const next = locked.locator(".badge-cell").filter({ hasText: "題海航行者" });
  await expect(next).toContainText(/作答 · 金・III.*累計作答 300 題/);
  await expect(next.getByRole("progressbar")).toHaveAttribute("aria-valuetext", "124 / 300 題");
  await expect(locked.locator(".badge-cell").filter({ hasText: "資深航海士" }).getByRole("progressbar")).toHaveAttribute("aria-valuetext", "目前第 6 級");
  // 已取得都排在未取得之前。
  const earnedBox = (await page.getByRole("region", { name: "已取得" }).boundingBox())!;
  expect(earnedBox.y + earnedBox.height).toBeLessThanOrEqual((await locked.boundingBox())!.y);
  await page.setViewportSize({ width: 390, height: 844 });
  const box = await wall.boundingBox();
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width).toBeLessThanOrEqual(390);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("hidden achievements show only hints and achievement chains reveal one step at a time", async ({ page }) => {
  let badges: Record<string, { progress?: number; earned_on?: string }> = { night_owl: { earned_on: "2026-10-19" }, combo_10: { progress: 7 }, answers_300: { progress: 1 } };
  await page.route("**/v1/learning-activity", (route) => route.fulfill({ json: learningActivity({ badges }) }));
  await page.goto("/achievements");
  await openAllBadges(page);
  const earned = page.getByRole("region", { name: "已取得" });
  const locked = page.getByRole("region", { name: "未取得" });
  // 已取得的隱藏成就：揭曉名稱、條件與日期，與一般成就放在同一區。
  await expect(earned.locator(".badge-cell").filter({ hasText: "夜貓子" })).toContainText(/特殊成就.*凌晨 0:00～4:59 作答累計 10 題.*2026\/10\/19 取得/);
  // 未取得：只有問號、稀有度與提示，不洩漏名稱、條件或進度。
  const combo = locked.locator(".badge-cell").filter({ hasText: "一口氣，一題都不能錯。" });
  await expect(combo).toContainText(/成就鏈 · 第 1 步.*？？？/);
  await expect(combo).not.toContainText("連對王");
  await expect(combo).not.toContainText("連續答對");
  await expect(combo.getByRole("progressbar")).toHaveCount(0);
  await expect(locked.locator(".badge-cell").filter({ hasText: "很厚、很厚的一本。" }).locator(".badge-rarity")).toHaveText("傳說");
  // 成就鏈後面的步驟完全不顯示，也不提示還有幾個（當作彩蛋）。
  await expect(locked).not.toContainText("十題只是開始。");
  // 依稀有度的取得數：夜貓子是普通。
  await expect(page.getByRole("list", { name: "依稀有度的取得數" }).getByRole("listitem").first()).toContainText(/^1/);
  // 取得第一步後，第二步以「？？？」與提示出現，第三步仍隱藏。
  badges = { ...badges, combo_10: { earned_on: "2026-10-20" }, combo_25: { progress: 12 } };
  await page.reload();
  await openAllBadges(page);
  await expect(earned.locator(".badge-cell").filter({ hasText: "連對王" })).toContainText("成就鏈 · 第 1 步");
  await expect(locked.locator(".badge-cell").filter({ hasText: "十題只是開始。" })).toContainText(/成就鏈 · 第 2 步.*？？？/);
  await expect(locked).not.toContainText("連對達人");
  await expect(locked).not.toContainText("再遠一點");
});

test("v7 goal, difficulty, media, combo and easter-egg achievements reuse the series and hidden cells", async ({ page }) => {
  await page.route("**/v1/learning-activity", (route) => route.fulfill({ json: learningActivity({ badges: {
    first_stage: { earned_on: "2026-10-20" }, stages_10: { progress: 1 }, difficulties_5: { progress: 2 },
    upload_youtube: { earned_on: "2026-10-19" }, export_kinds_4: { progress: 3 }, stage_streak_7: { progress: 4 },
    nemesis: { earned_on: "2026-10-21" },
  } }) }));
  await page.goto("/achievements");
  await openAllBadges(page);
  const earned = page.getByRole("region", { name: "已取得" }).locator(".badge-cell");
  const locked = page.getByRole("region", { name: "未取得" }).locator(".badge-cell");
  // 多層系列沿用層級小字；單一成就只顯示系列名稱。
  await expect(earned.filter({ hasText: "第一關" })).toContainText(/目標與關卡 · 銅・I.*第一次完成分天關卡.*2026\/10\/20 取得/);
  await expect(earned.filter({ hasText: "YouTube 教材" })).toContainText(/多元教材.*第一次用 YouTube 連結建立教材/);
  await expect(locked.filter({ hasText: "十關闖將" }).getByRole("progressbar")).toHaveAttribute("aria-valuetext", "1 / 10 關");
  await expect(locked.filter({ hasText: "難點剋星" }).getByRole("progressbar")).toHaveAttribute("aria-valuetext", "2 / 5 個");
  await expect(locked.filter({ hasText: "整理收藏家" }).getByRole("progressbar")).toHaveAttribute("aria-valuetext", "3 / 4 種");
  await expect(locked.filter({ hasText: "一週闖關" })).toContainText(/組合成就.*連續 7 天都完成分天關卡/);
  // 彩蛋：取得後才揭曉；未取得只有提示。
  await expect(earned.filter({ hasText: "宿敵" })).toContainText(/特殊成就.*錯誤率曾達 70%/);
  const onTime = locked.filter({ hasText: "說到做到。" });
  await expect(onTime).toContainText("？？？");
  await expect(onTime).not.toContainText("準時達陣");
  await expect(onTime.getByRole("progressbar")).toHaveCount(0);
});

test("new badge notice shows only server-claimed badges once", async ({ page }) => {
  let earned: Record<string, { earned_on: string }> = { first_answer: { earned_on: "2026-10-16" } };
  await page.route("**/v1/learning-activity", (route) => route.fulfill({ json: learningActivity({ badges: earned }) }));
  let pending: string[] = [];
  let claims = 0;
  await page.route("**/v1/learning-activity/celebrations/claim", route => {
    claims++;
    const badge_ids = pending;
    pending = [];
    return route.fulfill({ json: { ...emptyCelebrationClaim, badge_ids } });
  });
  // 伺服器已標記歷史徽章；首次讀取不補播。
  await page.goto("/");
  await expect(page.locator(".dashboard-standing")).toBeVisible();
  await expect(page.getByRole("status", { name: "獲得新徽章" })).toHaveCount(0);
  await expect.poll(() => claims).toBe(1);
  pending = ["first_concept", "future_badge"];
  earned = { ...earned, first_concept: { earned_on: "2026-10-22" } };
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.reload();
  const notice = page.getByRole("status", { name: "獲得新徽章" });
  await expect(notice).toContainText("點亮概念");
  await expect(notice).not.toContainText("初次作答");
  await expect(notice.locator(".badge-medal")).toHaveCSS("animation-name", "none");
  await notice.getByRole("button", { name: "關閉" }).click();
  await expect(notice).toHaveCount(0);
  await page.reload();
  await expect(page.locator(".dashboard-standing")).toBeVisible();
  await expect(page.getByRole("status", { name: "獲得新徽章" })).toHaveCount(0);
});

test("level-up closes by Escape and badge notice leaves page controls usable", async ({ page }) => {
  let level = 2;
  let earned: Record<string, { earned_on: string }> = { first_answer: { earned_on: "2026-10-16" } };
  await page.route("**/v1/learning-activity", (route) => route.fulfill({ json: learningActivity({ total: level * 100, level: [level, 0, 300], badges: earned }) }));
  let pending = false;
  let claims = 0;
  await page.route("**/v1/learning-activity/celebrations/claim", route => {
    claims++;
    const value = pending ? { ...emptyCelebrationClaim, level: 3, badge_ids: ["first_concept"] } : emptyCelebrationClaim;
    pending = false;
    return route.fulfill({ json: value });
  });
  await page.clock.install();
  await page.goto("/");
  await expect(page.locator(".dashboard-standing")).toBeVisible();
  // 關閉升級後焦點回到原本的位置（側欄的「成就」）。
  const progress = page.getByRole("navigation", { name: "主要導覽" }).getByRole("link", { name: "成就", exact: true });
  // 學習活動更新後，伺服器同次回傳升級與新徽章。
  await expect.poll(() => claims).toBe(1);
  await progress.focus();
  pending = true;
  level = 3;
  earned = { ...earned, first_concept: { earned_on: "2026-10-22" } };
  await page.clock.runFor(31_000);
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  const levelDialog = page.getByRole("dialog", { name: "升級了！第 3 級" });
  const badgeDialog = page.getByRole("status", { name: "獲得新徽章" });
  await expect(levelDialog).toHaveAttribute("aria-modal", "true");
  await expect(levelDialog.getByRole("button", { name: "太好了" })).toBeFocused();
  // 同時升級與取得徽章時，先只顯示升級。
  await expect(badgeDialog).toHaveCount(0);
  // 強制回應的對話框不自動關閉（WCAG 2.2.1），等再久也要由使用者關閉。
  await page.clock.runFor(60_000);
  await expect(levelDialog).toBeVisible();
  await expect(badgeDialog).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(levelDialog).toHaveCount(0);
  await expect(badgeDialog).toContainText("點亮概念");
  await expect(progress).toBeFocused();
  await progress.click();
  await expect(page).toHaveURL(/achievements/);
  await badgeDialog.getByRole("button", { name: "關閉" }).click();
  await expect(badgeDialog).toHaveCount(0);
});

test("dashboard hides learning numbers when learning activity is unavailable", async ({ page }) => {
  await mockLibrary(page, () => [withStudy()]);
  await page.goto("/");
  await expect(quickButton(page, "繼續學習")).toBeVisible();
  await expect(page.getByRole("region", { name: "今天的小事" })).toHaveCount(0);
  await expect(page.locator(".dashboard-standing")).toHaveCount(0);
  await page.goto("/achievements");
  await expect(page.getByText("無法讀取學習成就")).toBeVisible();
  await expect(page.locator(".level-card, .badge-collection")).toHaveCount(0);
  await page.goto("/profile");
  await expect(page.getByText("無法讀取學習統計")).toBeVisible();
  // 帳號設定不受影響。
  await expect(page.getByRole("region", { name: "帳號設定" }).getByRole("button", { name: "儲存名稱" })).toBeEnabled();
});

for (const count of [3, 6, 9, 24])
  for (const [width, height] of [[1440, 900], [1024, 768], [390, 844]]) {
    test(`dashboard map centers ${count} islands and labels never overlap at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height });
      await mockLibrary(page, () => manyMaterials(count));
      await page.goto("/");
      await expect(islands(page)).toHaveCount(count);
      const boxes = await page.locator(".map-island .island-flag").evaluateAll((elements) =>
        elements.map((element) => {
          const { left, top, right, bottom } = element.getBoundingClientRect();
          return { left, top, right, bottom, name: element.textContent ?? "" };
        }),
      );
      for (const [index, box] of boxes.entries())
        for (const other of boxes.slice(index + 1)) {
          const overlaps = box.left < other.right && other.left < box.right && box.top < other.bottom && other.top < box.bottom;
          expect(overlaps, `${box.name} / ${other.name}`).toBe(false);
        }
      // 小地圖 viewBox 是完整群島 bounds；初始視角以此中心置中。
      const viewport = (await page.locator(".island-map-viewport").boundingBox())!;
      const [x, y, w, h] = (await page.locator(".island-map-minimap").getAttribute("viewBox"))!.split(" ").map(Number);
      const view = await mapView(page);
      // 全部放得進畫面（回到全覽的縮放與開啟相同）時置中；島太多（全覽縮放 < 0.35）則聚焦在最近學習的島，見 24 座島的案例。
      await page.getByRole("button", { name: "回到全覽" }).click();
      await page.waitForTimeout(500);
      if (Math.abs((await mapView(page)).k - view.k) < 0.001) {
        expect(view.x + (x + w / 2) * view.k).toBeCloseTo(viewport.width / 2, 0);
        expect(view.y + (y + h / 2) * view.k).toBeCloseTo(viewport.height / 2, 0);
      }
      if (count === 24) {
        expect(Math.min((viewport.width - 48) / w, (viewport.height - 48) / h)).toBeLessThan(0.5);
        // 開啟縮放維持可讀，「回到全覽」才把全部島放進畫面。
        expect(view.k).toBeGreaterThanOrEqual(0.35);
        expect(view.k).toBeLessThanOrEqual(0.6);
      }
    });
  }

test("dashboard map pans, zooms and keeps a drag from opening an island", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mockLibrary(page, () => manyMaterials(9));
  await page.goto("/");
  await expect(islands(page)).toHaveCount(9);
  const viewport = (await page.locator(".island-map-viewport").boundingBox())!;
  const start = await mapView(page);
  // 拖曳海面：地圖跟著移動。
  await page.mouse.move(viewport.x + 40, viewport.y + 40);
  await page.mouse.down();
  await page.mouse.move(viewport.x + 140, viewport.y + 90, { steps: 6 });
  await page.mouse.up();
  const dragged = await mapView(page);
  expect(dragged.x - start.x).toBeCloseTo(100, 0);
  expect(dragged.y - start.y).toBeCloseTo(50, 0);
  await expect(page.locator(".island-map-hint")).toHaveCSS("opacity", "0");
  // 從島上開始拖曳不算點擊。
  const art = (await islands(page).filter({ hasText: "第 1 份｜" }).locator(".map-island-art").boundingBox())!;
  await page.mouse.move(art.x + art.width / 2, art.y + art.height / 2);
  await page.mouse.down();
  await page.mouse.move(art.x + art.width / 2 + 80, art.y + art.height / 2, { steps: 6 });
  await page.mouse.up();
  await expect(page).toHaveURL(/\/$/);
  // 滾輪以游標為中心放大：游標下的地圖點不移動（先回到全覽，避免碰到地圖邊界的限制）。
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.getByRole("button", { name: "回到全覽" }).click();
  const before = await mapView(page);
  const cursor = { x: viewport.width * 0.45, y: viewport.height * 0.45 };
  await page.mouse.move(viewport.x + cursor.x, viewport.y + cursor.y);
  await page.mouse.wheel(0, -300);
  const zoomed = await mapView(page);
  expect(zoomed.k).toBeGreaterThan(before.k);
  expect((cursor.x - zoomed.x) / zoomed.k).toBeCloseTo((cursor.x - before.x) / before.k, -1);
  // 按鈕與鍵盤：縮小、放大、回到全覽。
  await page.getByRole("button", { name: "縮小" }).click();
  expect((await mapView(page)).k).toBeLessThan(zoomed.k);
  await page.getByRole("button", { name: "回到全覽" }).click();
  expect(await mapView(page)).toEqual(before);
  await page.locator(".island-map-viewport").focus();
  await page.keyboard.press("+");
  expect((await mapView(page)).k).toBeGreaterThan(before.k);
  await page.keyboard.press("0");
  expect(await mapView(page)).toEqual(before);
  // 小地圖：點左上角，畫面移到地圖左上方。
  const minimap = (await page.getByRole("img", { name: "群島縮圖，點選可移動地圖" }).boundingBox())!;
  await page.mouse.click(minimap.x + 4, minimap.y + 4);
  const moved = await mapView(page);
  expect(moved.x).toBeGreaterThan(before.x);
  expect(moved.y).toBeGreaterThan(before.y);
  // 縮放有上限：放大到底後再按也不再變大。
  for (let step = 0; step < 12; step++) await page.getByRole("button", { name: "放大" }).click();
  const capped = (await mapView(page)).k;
  await page.getByRole("button", { name: "放大" }).click();
  expect((await mapView(page)).k).toBe(capped);
  // 點島嶼才開啟。
  await page.getByRole("button", { name: "回到全覽" }).click();
  await islands(page).first().getByRole("button").click();
  await expect(page).not.toHaveURL(/\/$/);
});

test("phone map keeps the full island list and hides the minimap", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockLibrary(page, () => manyMaterials(9));
  await page.goto("/");
  await expect(page.locator(".archipelago-head span")).toHaveText("9 份教材");
  await expect(islands(page)).toHaveCount(9);
  await expect(page.locator(".island-map-hint")).toHaveText("拖曳移動 · 滾輪或雙指縮放");
  await expect(page.locator(".island-map-minimap")).toBeHidden();
  await expect(page.getByRole("list", { name: "全部教材島嶼" }).getByRole("listitem")).toHaveCount(9);
  // 繼續學習在清單之前，不被長清單推到下面。
  const foot = (await quick(page).boundingBox())!;
  const list = (await page.getByRole("list", { name: "全部教材島嶼" }).boundingBox())!;
  expect(foot.y).toBeLessThan(list.y);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(page.getByRole("list", { name: "全部教材島嶼" })).toBeHidden();
  await expect(page.locator(".island-map-minimap")).toBeVisible();
});

test("dashboard islands read the progress summary instead of the full outline", async ({ page }) => {
  const second = { ...material, material_id: uuid(7), display_name: "Second.pdf", created_at: "2026-09-11T00:00:00Z" };
  const requested: string[] = [];
  page.on("request", (request) => requested.push(new URL(request.url()).pathname + new URL(request.url()).search));
  await page.route(/\/progress-summary/, (route) => {
    const url = new URL(route.request().url());
    const id = url.pathname.split("/")[3];
    const session = url.searchParams.get("study_session_id");
    return route.fulfill({ json: {
      schema: "progress-summary/v1", material_id: id, knowledge_structure_revision: revision, study_session_id: session,
      concept_count: session ? 12 : 40, completed_count: session ? 5 : 0,
      current_concept_id: session ? `concept:sha256:${"b".repeat(64)}` : null, current_concept_label: session ? "堆疊與佇列" : null,
    } });
  });
  await mockLibrary(page, () => [withStudy("active"), second]);
  await page.goto("/");
  await expect(page.getByRole("button", { name: `${longName}，學習中：堆疊與佇列` })).toBeVisible();
  await expect(page.getByRole("button", { name: "Second.pdf，尚未開始 · 40 個概念" })).toBeVisible();
  await expect(islands(page).filter({ hasText: longName }).locator(".progress-ring")).toContainText("5");
  expect(requested.some((path) => path.includes(`/progress-summary?study_session_id=${sessionId}`))).toBe(true);
  expect(requested.filter((path) => /\/outline|\/map-progress/.test(path))).toEqual([]);
});

for (const [width, height, fits] of [[1920, 950, true], [2560, 1300, true], [1440, 760, true], [1366, 680, true], [1229, 691, true], [1024, 768, false], [1024, 576, false]] as const)
  test(`home ${fits ? "fits the window without scrolling" : "keeps a readable map and scrolls"} at ${width}×${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await mockLibrary(page, () => manyMaterials(9));
    await page.route("**/v1/learning-activity", (route) => route.fulfill({ json: learningActivity({
      quests: [{ kind: "mark_cards", progress: 0, target: 5, done: false }, { kind: "continue_study", progress: 0, target: 1, done: false }],
    }) }));
    await page.goto("/");
    await expect(islands(page)).toHaveCount(9);
    await expect(page.getByRole("region", { name: "今天的小事" })).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollHeight - innerHeight);
    const map = (await page.locator(".island-map-viewport").boundingBox())!;
    // 1024×576 以上（例如 1536 螢幕放大 150%）不用捲動就看得到「繼續」。
    await expect(quickButton(page, "繼續學習")).toBeInViewport({ ratio: 1 });
    if (fits) {
      expect(overflow).toBeLessThanOrEqual(0);
    } else {
      // 較小的螢幕：地圖維持最小高度，頁面照常捲動。
      expect(overflow).toBeGreaterThan(0);
      expect(map.height).toBeGreaterThanOrEqual(380);
    }
  });

function expectFlagsInMap(
  flags: { top: number; bottom: number; left: number; right: number }[],
  map: { x: number; y: number; width: number; height: number },
) {
  for (const flag of flags) {
    expect(flag.top).toBeGreaterThanOrEqual(map.y);
    expect(flag.bottom).toBeLessThanOrEqual(map.y + map.height);
    expect(flag.left).toBeGreaterThanOrEqual(map.x);
    expect(flag.right).toBeLessThanOrEqual(map.x + map.width);
  }
}

test("home at 1536×730 opens with every island label inside the map and the quests inside the window", async ({ page }) => {
  await page.setViewportSize({ width: 1536, height: 730 });
  await mockLibrary(page, () => manyMaterials(9));
  await page.route("**/v1/learning-activity", (route) => route.fulfill({ json: learningActivity({
    quests: [{ kind: "mark_cards", progress: 0, target: 5, done: false }, { kind: "continue_study", progress: 0, target: 1, done: false }],
  }) }));
  await page.goto("/");
  await expect(islands(page)).toHaveCount(9);
  const map = (await page.locator(".island-map-viewport").boundingBox())!;
  const flags = await page.locator(".map-island:not(.is-new) .island-flag").evaluateAll((nodes) => nodes.map((node) => {
    const { top, bottom, left, right } = node.getBoundingClientRect();
    return { top, bottom, left, right };
  }));
  expect(flags).toHaveLength(9);
  expectFlagsInMap(flags, map);
  const quests = (await page.getByRole("region", { name: "今天的小事" }).boundingBox())!;
  expect(quests.y + quests.height).toBeLessThanOrEqual(730);
  expect(await page.evaluate(() => document.documentElement.scrollHeight - innerHeight)).toBeLessThanOrEqual(0);
});

// 地圖視窗不能是捲動容器：島按鈕取得焦點時瀏覽器若把它捲進來，reveal() 不知道，島和旗標會滑出畫面。
test("tabbing to the next island on a phone keeps the island and its goal flag inside the map", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const items = manyMaterials(3);
  await mockLibrary(page, () => items);
  const goals = items.map((item, index) => {
    const summary = goalSummary(goalView(item.material_id, revision, runId, `concept:sha256:${"b".repeat(64)}`), `第 ${index + 1} 份`);
    return Object.assign(summary, { days_remaining: 5 + index });
  });
  await page.route("**/v1/learning-goals", (route) => route.fulfill({ json: { schema: "learning-goals/v1", today: "2026-10-24", goals } }));
  await page.goto("/");
  await expect(islands(page)).toHaveCount(3);
  const viewport = page.locator(".island-map-viewport");
  const settled = async () => {
    let previous = "";
    await expect.poll(async () => {
      const now = JSON.stringify(await mapView(page));
      const same = now === previous;
      previous = now;
      return same;
    }, { intervals: [400] }).toBe(true);
  };
  await islands(page).first().getByRole("button").focus();
  await settled();
  await page.keyboard.press("Tab");
  await expect(islands(page).nth(1).getByRole("button")).toBeFocused();
  await settled();
  const map = (await viewport.boundingBox())!;
  expect(await viewport.evaluate((element) => [element.scrollLeft, element.scrollTop])).toEqual([0, 0]);
  const island = islands(page).nth(1);
  const button = (await island.getByRole("button").boundingBox())!;
  const flag = (await island.locator(".island-goal-flag").boundingBox())!;
  expect(button.x + button.width / 2).toBeGreaterThanOrEqual(map.x);
  expect(button.x + button.width / 2).toBeLessThanOrEqual(map.x + map.width);
  expect(flag.x).toBeGreaterThanOrEqual(map.x);
  expect(flag.x + flag.width).toBeLessThanOrEqual(map.x + map.width);
  expect(flag.y).toBeGreaterThanOrEqual(map.y);
  expect(flag.y + flag.height).toBeLessThanOrEqual(map.y + map.height);
});

// 開場置中要等教材和學習目標都到了才決定，不能因為誰先回來而不同：固定置中在目標最緊迫的島。
for (const order of ["goals-first", "library-first"] as const) {
  test(`home opens on the most urgent goal island when ${order}`, async ({ page }) => {
    await page.setViewportSize({ width: 1536, height: 730 });
    const items = manyMaterials(24);
    // 最近學習的是第 17 份，但目標最緊迫的是第 5 份：開場置中看目標，不看最近學習。
    items[16] = { ...items[16], study_sessions: [{ ...active, started_at: "2026-10-01T00:00:00Z" }] };
    const urgent = Object.assign(goalSummary(goalView(items[4].material_id, revision, runId, `concept:sha256:${"b".repeat(64)}`), "第 5 份"), { days_remaining: 1 });
    const relaxed = Object.assign(goalSummary(goalView(items[9].material_id, revision, runId, `concept:sha256:${"b".repeat(64)}`), "第 10 份"), { days_remaining: 9 });
    let release!: () => void;
    const gate = new Promise<void>((resolve) => { release = resolve; });
    await page.route("**/v1/materials", async (route) => {
      if (order === "goals-first") await gate;
      await route.fulfill({ json: { schema: "material-library/v1", materials: items } });
    });
    await page.route("**/v1/learning-goals", async (route) => {
      if (order === "library-first") await gate;
      await route.fulfill({ json: { schema: "learning-goals/v1", today: "2026-10-24", goals: [relaxed, urgent] } });
    });
    const firstArrived = page.waitForResponse((response) => new URL(response.url()).pathname === (order === "goals-first" ? "/v1/learning-goals" : "/v1/materials"));
    await page.goto("/");
    await firstArrived;
    release();
    await expect(islands(page)).toHaveCount(24);
    await expect(page.locator(".island-map-viewport")).toHaveAttribute("aria-busy", "false");
    const map = (await page.locator(".island-map-viewport").boundingBox())!;
    // 離地圖中心最近的島就是開場置中的島。
    await expect.poll(async () => {
      const boxes = await islands(page).evaluateAll((nodes) => nodes.map((node) => {
        const rect = node.querySelector("button")!.getBoundingClientRect();
        return { name: node.querySelector("b")?.textContent ?? "", x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
      }));
      const near = boxes.map((box) => ({ ...box, d: Math.hypot(box.x - (map.x + map.width / 2), box.y - (map.y + map.height / 2)) })).sort((a, b) => a.d - b.d)[0];
      return near.name;
    }).toContain("第 5 份");
  });
}

test("24 islands open readable on the most recently studied island and the fit button still shows all", async ({ page }) => {
  await page.setViewportSize({ width: 1536, height: 730 });
  const items = manyMaterials(24);
  // 最近學習的是第 17 份，不是第一份或最新建立的。
  items[16] = { ...items[16], study_sessions: [{ ...active, started_at: "2026-10-01T00:00:00Z" }] };
  items[0] = { ...items[0], study_sessions: [{ ...active, started_at: "2026-09-01T00:00:00Z" }] };
  await mockLibrary(page, () => items);
  await page.goto("/");
  await expect(islands(page)).toHaveCount(24);
  const map = (await page.locator(".island-map-viewport").boundingBox())!;
  expect((await mapView(page)).k).toBeCloseTo(0.6, 2);
  const recent = page.locator(".map-island", { hasText: "第 17 份" });
  const inside = async () => {
    const flag = (await recent.locator(".island-flag").boundingBox())!;
    const goalFlag = (await recent.locator(".island-flag-text").boundingBox())!;
    for (const box of [flag, goalFlag]) {
      expect(box.x).toBeGreaterThanOrEqual(map.x); expect(box.y).toBeGreaterThanOrEqual(map.y);
      expect(box.x + box.width).toBeLessThanOrEqual(map.x + map.width); expect(box.y + box.height).toBeLessThanOrEqual(map.y + map.height);
    }
  };
  await inside();
  await page.getByRole("button", { name: "回到全覽" }).click();
  await expect.poll(async () => (await mapView(page)).k).toBeLessThan(0.5);
  const flags = await page.locator(".map-island:not(.is-new) .island-flag").evaluateAll((nodes) => nodes.map((node) => {
    const { top, bottom, left, right } = node.getBoundingClientRect();
    return { top, bottom, left, right };
  }));
  expectFlagsInMap(flags, map);
});

// 常見的 1536×864：接續學習卡、一條 Podcast、三件每日小事與兩個關卡（教材名很長）剛好放進右欄，右欄不必捲動；
// 關卡列上行是「今天的關卡」，下行是完整教材名稱，換行但不截斷。
test("1536×864 right column holds the continue card, podcast and five tasks without scrolling and goal rows show the full material name", async ({ page }) => {
  await page.setViewportSize({ width: 1536, height: 864 });
  // 一般長度的教材名（約 25 字，在 330px 的右欄會換成兩行）。
  const names = ["AI Agent 權限控管與濫用風險", "Gemma｜Demo 01｜生成式 AI 多媒體", "Gemma｜Demo 02｜網路與可靠傳輸"];
  const items = manyMaterials(3).map((item, index) => ({ ...item, display_name: names[index] }));
  await mockLibrary(page, () => items);
  await page.route("**/v1/learning-activity", (route) => route.fulfill({ json: learningActivity({
    quests: [{ kind: "mark_cards", progress: 0, target: 5, done: false }, { kind: "continue_study", progress: 0, target: 1, done: false },
      { kind: "finish_podcast_episode", progress: 0, target: 1, done: false, material_id: materialId, podcast_id: uuid(30), episode_index: 0 }],
  }) }));
  await page.route(/\/v1\/learning-goals/, (route) => route.fulfill({ json: { schema: "learning-goals/v1", today: "2026-10-24",
    goals: [1, 2].map((index) => goalSummary(goalView(items[index].material_id, revision, runId, `concept:sha256:${"b".repeat(64)}`), items[index].display_name)) } }));
  await page.route("**/v1/podcasts", (route) => route.fulfill({ json: { schema: "podcast-list/v1", podcasts: [{
    podcast_id: uuid(30), material_id: materialId, material_name: longName, knowledge_structure_revision: revision, name: "網路與可靠傳輸 Podcast",
    delivery: "solo", video_enabled: false, concept_ids: [`concept:sha256:${"b".repeat(64)}`], status: "ready", error_code: null,
    version: 1, created_at: "2026-09-12T00:00:00Z", episode_count: 2, completed_episodes: 2, duration_seconds: 600, is_current_revision: true }] } }));
  await page.route("**/v1/podcasts/*/progress", (route) => route.fulfill({ json: { schema: "podcast-progress/v1", podcast_id: uuid(30), credited_seconds: 0,
    current: { episode_index: 0, position_seconds: 76, updated_at: "2026-10-22T09:00:00Z" }, episodes: [{ episode_index: 0, position_seconds: 76, completed: false }] } }));
  await page.goto("/");
  await expect(page.locator(".dashboard-quests .quest-row")).toHaveCount(5);
  await expect(quick(page).getByRole("button", { name: /繼續收聽/ })).toBeVisible();
  const side = page.locator(".dashboard-side");
  const metrics = await side.evaluate((element) => ({ scroll: element.scrollHeight, client: element.clientHeight }));
  expect(metrics.scroll).toBeLessThanOrEqual(metrics.client);
  expect(await page.evaluate(() => document.documentElement.scrollHeight - innerHeight)).toBeLessThanOrEqual(0);
  // 關卡列：上行固定文字，下行是完整名稱（元素內沒有被省略）。
  const goalRow = page.locator(".goal-quest").first();
  await expect(goalRow.locator("b")).toHaveText("今天的關卡");
  await expect(goalRow.locator(".quest-material")).toHaveText(items[1].display_name);
  expect(await goalRow.locator(".quest-material").evaluate((element) => element.scrollWidth <= element.clientWidth + 1 && getComputedStyle(element).textOverflow !== "ellipsis")).toBe(true);
});

test("1536×730 with five daily tasks scrolls inside the right column and not the page", async ({ page }) => {
  await page.setViewportSize({ width: 1536, height: 730 });
  const items = manyMaterials(9);
  await mockLibrary(page, () => items);
  await page.route("**/v1/learning-activity", (route) => route.fulfill({ json: learningActivity({
    quests: [{ kind: "mark_cards", progress: 0, target: 5, done: false }, { kind: "continue_study", progress: 0, target: 1, done: false }],
  }) }));
  await page.route(/\/v1\/learning-goals/, (route) => route.fulfill({ json: { schema: "learning-goals/v1", today: "2026-10-24",
    goals: [0, 1, 2].map((index) => goalSummary(goalView(items[index].material_id, revision, runId, `concept:sha256:${"b".repeat(64)}`), items[index].display_name)) } }));
  await page.goto("/");
  await expect(page.locator(".dashboard-quests .quest-row")).toHaveCount(5);
  const side = page.locator(".dashboard-side");
  const [map, column] = await Promise.all([page.locator(".archipelago").boundingBox(), side.boundingBox()]);
  expect(column!.y + column!.height).toBeLessThanOrEqual(map!.y + map!.height + 1);
  expect(await page.evaluate(() => document.documentElement.scrollHeight - innerHeight)).toBeLessThanOrEqual(0);
  const metrics = await side.evaluate((element) => ({ scroll: element.scrollHeight, client: element.clientHeight }));
  expect(metrics.scroll).toBeGreaterThan(metrics.client);
  const lastTask = page.locator(".dashboard-quests .quest-row").last();
  await expect(lastTask).not.toBeInViewport({ ratio: 1 });
  await side.evaluate((element) => element.scrollTo(0, element.scrollHeight));
  await expect(lastTask).toBeInViewport({ ratio: 1 });
  expect(await page.evaluate(() => document.documentElement.scrollHeight - innerHeight)).toBeLessThanOrEqual(0);
});

test("achievements open the full badge list full width and keep three or more columns beside the sidebar", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 900 });
  await page.route("**/v1/learning-activity", (route) => route.fulfill({ json: learningActivity({}) }));
  await page.goto("/achievements");
  await expect(page.getByRole("region", { name: /^第 \d+ 級$/ })).toBeVisible();
  // 全部徽章收合時看不到每一格；展開後在下方全寬排列，整頁跟著變長。
  await expect(page.locator(".badge-cell")).toHaveCount(0);
  await openAllBadges(page);
  await expect(page.getByRole("region", { name: "成就總覽" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollHeight > innerHeight)).toBe(true);
  // 側欄占寬後 1440 與 1536 仍是三欄以上，不退成兩欄。
  for (const width of [1440, 1536]) {
    await page.setViewportSize({ width, height: 900 });
    const columns = await page.locator(".badge-grid").first().evaluate((element) => getComputedStyle(element).gridTemplateColumns.split(" ").length);
    expect(columns).toBeGreaterThanOrEqual(3);
  }
  // 手機兩欄上下排列、不橫向捲動。
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("an in-flight celebration remains valid when learning activity changes", async ({ page }) => {
  let level = 3;
  let calls = 0;
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/v1/learning-activity", route => route.fulfill({ json: learningActivity({ total: 600, level: [level, 0, 400] }) }));
  await page.route("**/v1/learning-activity/celebrations/claim", async route => {
    const first = ++calls === 1;
    if (first) await held;
    await route.fulfill({ json: { ...emptyCelebrationClaim, level: first ? 3 : null } });
  });
  await page.clock.install();
  await page.goto("/");
  await expect.poll(() => calls).toBe(1);
  level = 4;
  await page.clock.runFor(31_000);
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page.locator(".dashboard-standing")).toContainText("第 4 級");
  await expect.poll(() => calls).toBe(2);
  release();
  await expect(page.getByRole("dialog", { name: "升級了！第 3 級" })).toBeVisible();
});

test("sound switch silences cues and is remembered after reload", async ({ page }) => {
  await mockLibrary(page, () => [withStudy()]);
  await page.route("**/v1/learning-activity", (route) => route.fulfill({ json: learningActivity({ total: 245, level: [2, 145, 150] }) }));
  await page.route("**/v1/learning-activity/rhythm?*", (route) => route.fulfill({ json: learningRhythm({}) }));
  await page.route("**/v1/account/sessions", (route) => route.fulfill({ json: { schema: "account-sessions/v2", sessions: [] } }));
  // 以假的 AudioContext 計算被建立的發聲節點數。
  await page.addInitScript(() => {
    const w = window as unknown as { oscillators: number; AudioContext: unknown };
    w.oscillators = 0;
    const param = () => ({ value: 0, setValueAtTime() {}, linearRampToValueAtTime() {}, exponentialRampToValueAtTime() {} });
    const node = () => ({ gain: param(), frequency: param(), Q: param(), threshold: param(), ratio: param(), delayTime: param(), connect: (next: unknown) => next });
    w.AudioContext = class {
      state = "running"; currentTime = 0; sampleRate = 8000; destination = {};
      resume() { return Promise.resolve(); }
      createGain() { return node(); }
      createDynamicsCompressor() { return node(); }
      createDelay() { return node(); }
      createBiquadFilter() { return node(); }
      createBuffer(_: number, length: number) { return { getChannelData: () => new Float32Array(length) }; }
      createBufferSource() { return { ...node(), start() {}, stop() {} }; }
      createOscillator() { w.oscillators++; return { ...node(), start() {}, stop() {} }; }
    };
  });
  const oscillators = () => page.evaluate(() => (window as unknown as { oscillators: number }).oscillators);
  const clickSecondaryButton = () => page.evaluate(() => {
    const button = Object.assign(document.createElement("button"), { className: "secondary-button", type: "button", textContent: "測試" });
    document.body.append(button);
    button.click();
    button.remove();
  });
  await page.goto("/profile");
  const toggle = page.getByRole("checkbox", { name: "播放操作音效" });
  await expect(toggle).toBeChecked();
  await clickSecondaryButton();
  expect(await oscillators()).toBeGreaterThan(0);
  await toggle.uncheck();
  const silent = await oscillators();
  await clickSecondaryButton();
  expect(await oscillators()).toBe(silent);
  await page.reload();
  await expect(page.getByRole("checkbox", { name: "播放操作音效" })).not.toBeChecked();
  await clickSecondaryButton();
  expect(await oscillators()).toBe(0);
  await page.getByRole("checkbox", { name: "播放操作音效" }).check();
  expect(await oscillators()).toBeGreaterThan(0);
});
