/**
 * 驗證成就總覽與徽章清單。
 *
 * 涵蓋情境：經驗值規則與每週統計、徽章系列進度、隱藏成就揭曉及完整清單排版。
 * 測試環境：以 dashboard-mocks.ts 模擬教材清單及首頁 API，並使用 learning-activity 測試資料設定學習活動與節奏。
 */

import { expect, test, type Page } from "@playwright/test";
import { learningActivity, learningRhythm } from "../../fixtures/learning-activity";
import { uuid, material, withStudy, mockLibrary, mockDashboard } from "./dashboard-mocks";

test.beforeEach(mockDashboard);

// 全部徽章和規則平常收合；要看每一格徽章或規則表先按「看全部 N 個徽章和特別成就」展開。
const openAllBadges = (page: Page) => page.getByRole("button", { name: /^看全部 \d+ 個徽章和特別成就$/ }).click();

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
  // 側欄占寬後 1536px 仍是三欄以上，不退成兩欄。
  for (const width of [1536]) {
    await page.setViewportSize({ width, height: 900 });
    const columns = await page.locator(".badge-grid").first().evaluate((element) => getComputedStyle(element).gridTemplateColumns.split(" ").length);
    expect(columns).toBeGreaterThanOrEqual(3);
  }
  // 手機兩欄上下排列、不橫向捲動。
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});
