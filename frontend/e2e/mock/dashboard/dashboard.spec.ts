/**
 * 驗證首頁教材島嶼、學習活動與成就。
 *
 * 涵蓋情境：教材狀態與接續入口、島嶼地圖操作、每日任務與目標、學習節奏、等級及徽章通知。
 * 測試環境：以 mock API 回應驅動前端。
 */

import { expect, test, type Page } from "@playwright/test";
import type { MaterialLibraryItem } from "../../../src/api/contracts";
import { goalSummary, goalView } from "../../fixtures/learning-goals";
import { emptyCelebrationClaim, learningActivity } from "../../fixtures/learning-activity";
import { uuid, materialId, runId, sessionId, learnerId, revision, longName, material, active, unavailable, withStudy, mockLibrary, mockDashboard } from "./dashboard-mocks";

const mapPath = `/materials/${materialId}/runs/${runId}/knowledge-structures/${encodeURIComponent(revision)}`;

const studyPath = `${mapPath}/study-sessions/${sessionId}`;

test.beforeEach(mockDashboard);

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
