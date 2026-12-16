/**
 * 驗證個人檔案頁的學習節奏、裝置清單與音效設定。
 *
 * 涵蓋情境：週期切換與前期翻閱、讀取失敗後的顯示、桌機排版及重新載入後保留音效設定。
 * 測試環境：以 dashboard-mocks.ts 模擬教材清單及首頁 API，並以 learning-activity 測試資料設定學習記錄。
 */

import { expect, test } from "@playwright/test";
import { learningActivity, learningRhythm } from "../../fixtures/learning-activity";
import { unavailable, withStudy, mockLibrary, mockDashboard } from "./dashboard-mocks";

test.beforeEach(mockDashboard);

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

test("profile overview shows dashes when the library cannot be read", async ({ page }) => {
  await page.route("**/v1/materials", (route) => route.fulfill({ status: 503, json: unavailable }));
  await page.route("**/v1/learning-activity", (route) => route.fulfill({ json: learningActivity({ answers: [10, 7] }) }));
  await page.goto("/profile");
  const stats = page.getByRole("region", { name: "學習總覽" }).locator(".profile-stat-list strong");
  // 作答數與答對率來自學習活動，不受教材清單失敗影響。
  await expect(stats).toHaveText(["—", "—", "—", "10", "70%"]);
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
