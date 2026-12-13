/**
 * 驗證 Podcast 的建立、管理與播放。
 *
 * 涵蓋情境：教材和概念選取、製作進度及恢復、播放和逐字稿、改名刪除及續播。
 * 測試環境：以 mock API 回應驅動前端。
 */

import { expect, test } from "@playwright/test";
import { materialId, runId, sessionId, structureRevision, workspaceView, mockKnowledgeMapApi, json } from "../../fixtures/knowledge-map";
import { podcastId, mockPodcasts } from "./podcast-mocks";

const createPath = `/materials/${materialId}/runs/${runId}/knowledge-structures/${encodeURIComponent(structureRevision)}/create-podcast`;

test("management menu renames with conflict recovery; deletion needs confirmation", async ({ page }) => {
  const fixture = await mockPodcasts(page);
  await page.goto("/podcasts");
  const positionKey = await page.evaluate(async (id) => { const session = await (await fetch("/v1/session")).json(); const key = `studydy.podcast.position:${session.learner_id}:${id}`; localStorage.setItem(key, JSON.stringify({episode: 1, time: 10})); return key; }, podcastId);
  await page.getByRole("button", { name: "管理 Podcast「我的 Podcast」" }).click();
  await page.getByRole("button", { name: "重新命名", exact: true }).click();
  const dialog = page.getByRole("form", { name: "重新命名Podcast" });
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.locator(".library-item").getByRole("heading", { name: "我的 Podcast", exact: true })).toHaveCount(0);
  await dialog.getByLabel("Podcast 名稱").fill("字".repeat(41));
  await expect(dialog.getByLabel("Podcast 名稱")).toHaveValue("字".repeat(40));
  await dialog.getByLabel("Podcast 名稱").fill("更新後的名稱");
  fixture.conflict();
  await dialog.getByRole("button", { name: "儲存", exact: true }).click();
  await expect(dialog.getByRole("alert")).toBeVisible();
  await expect(dialog.getByLabel("Podcast 名稱")).toHaveValue("更新後的名稱");
  await expect.poll(() => fixture.view.version).toBe(2);
  await dialog.getByRole("button", { name: "儲存", exact: true }).click();
  await expect(page.getByRole("heading", { name: "更新後的名稱" })).toBeVisible();
  await expect(dialog).toHaveCount(0);
  await page.getByRole("button", { name: "查看進度" }).click();
  await expect(page.locator(".podcast-management")).toHaveCount(0);
  await page.getByRole("button", { name: "回到 Podcast", exact: true }).click();
  await page.getByRole("button", { name: "管理 Podcast「更新後的名稱」" }).click();
  await page.getByRole("button", { name: "刪除 Podcast", exact: true }).click();
  await page.getByRole("group", { name: "刪除 Podcast 確認" }).getByRole("button", { name: "取消", exact: true }).click();
  expect(fixture.deletes()).toBe(0);
  await page.getByRole("button", { name: "管理 Podcast「更新後的名稱」" }).click();
  await page.getByRole("button", { name: "刪除 Podcast", exact: true }).click();
  await page.getByRole("button", { name: "確認刪除 Podcast" }).click();
  await expect(page.getByRole("heading", { name: "讓教材說給你聽" })).toBeVisible();
  await expect(page.getByText("挑選概念，選擇雙人對談或單人解說，也可勾選教學影片。生成後保存在你的帳號，隨時可以再聽。")).toBeVisible();
  expect(fixture.deletes()).toBe(1);
  expect(await page.evaluate(key => localStorage.getItem(key), positionKey)).toBeNull();
});

test("account creation chooses a material once and keeps name editing usable on mobile", async ({ page }) => {
  await mockPodcasts(page);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/podcasts/new");
  await page.getByRole("group", { name: "選擇教材" }).getByRole("button").first().click();
  const name = page.getByLabel("Podcast 名稱", { exact: true });
  await expect(name).toBeVisible();
  await expect(page).toHaveURL(new RegExp('/create-podcast$'));
  await expect(page.getByLabel("選擇教材")).toHaveCount(0);
  // 從全站選教材進入（已在教材頁首內）仍保留返回全站 Podcast。
  await expect(page.getByRole("button", { name: "回到 Podcast", exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await name.fill("字".repeat(41));
  await expect(name).toHaveValue("字".repeat(40));
  await name.fill("手機建立測試");
  await page.getByRole("button", {name:"講解方式",exact:true}).click();
  await expect(page.getByRole("button", { name: "開始製作 Podcast" })).toBeEnabled();
});

test("material collections filter both products while outer navigation opens the whole account", async ({ page }) => {
  const fixture = await mockPodcasts(page);
  const otherMaterial = "99999999-9999-4999-8999-999999999999";
  const secondPodcast = "88888888-8888-4888-8888-888888888888";
  await page.route("**/v1/podcasts", route => json(route, { schema: "podcast-list/v1", podcasts: [fixture.view, { ...fixture.view, podcast_id: secondPodcast, material_id: otherMaterial, name: "別的教材 Podcast" }] }));
  const card = { version: 1, card_set_id: "55555555-5555-4555-8555-555555555555", material_id: materialId,
    material_name: fixture.view.material_name, knowledge_structure_revision: structureRevision,
    name: "此教材卡組", card_count: 2, created_at: fixture.view.created_at, is_current_revision: true, moved_to_card_set_id: null,
    generation: { status: "ready", stage: "complete", completed: 2, total: 2, error_code: null, cached: 0 } };
  await page.route("**/v1/card-sets", route => json(route, { schema: "card-set-list/v1", card_sets: [card, { ...card, card_set_id: secondPodcast, material_id: otherMaterial, name: "別的教材卡組" }] }));
  await page.goto('/');
  await page.getByRole('navigation', { name: '主要導覽' }).getByRole('link', { name: 'Podcast', exact: true }).click();
  await expect(page.getByRole('navigation', { name: '主要導覽' }).getByRole('link', { name: 'Podcast', exact: true })).toHaveAttribute('aria-current', 'page');
  await expect(page.locator('.podcast-tile')).toHaveCount(2);
  await page.goto(`/materials/${materialId}/podcasts`);
  await expect(page.locator('.podcast-tile')).toHaveCount(1);
  const materialNav = page.getByRole('navigation', { name: '教材導覽' });
  await expect(materialNav.getByRole('link', { name: '聽 Podcast', exact: true })).toHaveAttribute('aria-current', 'page');
  const navBox = (await page.locator('.rail').boundingBox())!;
  const createBox = (await page.getByRole('button', { name: '建立 Podcast', exact: true }).boundingBox())!;
  expect(createBox.x).toBeGreaterThanOrEqual(navBox.x + navBox.width);
  await expect(page.getByRole('heading', { name: '別的教材 Podcast' })).toHaveCount(0);
  await page.getByRole('button', { name: '查看進度', exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/materials/${materialId}/podcasts/${podcastId}$`));
  await expect(materialNav.getByRole('link', { name: '聽 Podcast', exact: true })).toHaveAttribute('aria-current', 'page');
  // 教材內子頁保留回到列表的返回；用側欄的「聽 Podcast」也回到列表。
  await expect(page.getByRole('button', { name: '回到聽 Podcast', exact: true })).toBeVisible();
  await materialNav.getByRole('link', { name: '聽 Podcast', exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/materials/${materialId}/podcasts$`));
  await materialNav.getByRole('link', { name: '翻卡片', exact: true }).click();
  await expect(page.locator('.library-item')).toHaveCount(1);
  await expect(page.getByRole('heading', { name: '此教材卡組' })).toBeVisible();
  const cardsNav = (await page.locator('.rail').boundingBox())!;
  const cardsCreate = (await page.getByRole('button', { name: '建立卡組', exact: true }).boundingBox())!;
  expect(cardsCreate.x).toBeGreaterThanOrEqual(cardsNav.x + cardsNav.width);
  await page.getByRole('button', { name: '建立卡組', exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/materials/${materialId}/runs/${runId}/knowledge-structures/${encodeURIComponent(structureRevision)}/create-cards$`));
  await expect(page.getByLabel('選擇教材')).toHaveCount(0);
  await expect(materialNav.getByRole('link', { name: '翻卡片', exact: true })).toHaveAttribute('aria-current', 'page');
  await page.goto('/');
  await page.getByRole('navigation', { name: '主要導覽' }).getByRole('link', { name: /^翻卡片/ }).click();
  await expect(page.getByRole('navigation', { name: '主要導覽' }).getByRole('link', { name: /^翻卡片/ })).toHaveAttribute('aria-current', 'page');
  await expect(page.locator('.library-item')).toHaveCount(2);
});

test("podcast creation keeps manual selection and settings without recommendations or material switching", async ({ page }) => {
  const fixture = await mockPodcasts(page);
  const unnecessaryReads: string[] = [];
  page.on('request', request => { const path = new URL(request.url()).pathname; if (path === '/v1/materials' || path.endsWith('/progress')) unnecessaryReads.push(path); });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(createPath);
  const selection = page.getByRole('region', { name: '選擇 Podcast 概念' });
  const settings = page.getByRole('region', { name: '講解方式', exact: true });
  await expect(page.getByLabel('選擇教材')).toHaveCount(0);
  await expect(selection).toBeVisible(); await expect(settings).toBeVisible();
  expect((await selection.boundingBox())!.x).toBeLessThan((await settings.boundingBox())!.x);
  // 全選／取消全選與搜尋同一列（與建立卡組相同）。
  const searchBox = (await selection.getByRole('searchbox').boundingBox())!;
  const selectAll = (await selection.getByRole('button', { name: '全選', exact: true }).boundingBox())!;
  expect(Math.abs(selectAll.y + selectAll.height / 2 - (searchBox.y + searchBox.height / 2))).toBeLessThanOrEqual(4);
  await selection.locator('.podcast-concept-option').last().getByRole('checkbox').uncheck();
  await selection.getByRole('button', { name: /^已選 / }).click();
  await expect(selection).toContainText('已選 1');
  await expect(selection.getByRole('checkbox')).toHaveCount(1);
  await selection.getByRole('button', {name:'未選 1', exact:true}).click();
  await expect(selection.getByRole('checkbox')).toHaveCount(1);
  await expect(selection.getByRole('checkbox')).not.toBeChecked();
  await selection.getByRole('button', {name:'全部 2', exact:true}).click();
  await page.setViewportSize({ width: 390, height: 844 });
  const controls = page.getByRole('navigation', { name: 'Podcast 設定區域' });
  await expect(controls.getByRole('button')).toHaveText(['選擇概念', '講解方式']);
  await controls.getByRole('button', { name: '講解方式', exact: true }).click();
  await expect(settings).toBeVisible(); await expect(selection).toBeHidden();
  await settings.getByLabel('單人解說', { exact: false }).check();
  await expect(settings.getByRole('radio')).toHaveCount(2);
  await controls.getByRole('button', { name: '選擇概念', exact: true }).click();
  await expect(selection).toContainText('已選 1');
  await selection.getByRole('button', { name: /^已選 / }).click();
  await selection.getByRole('button', { name: '取消全選', exact: true }).click();
  await expect(selection.getByRole('button', {name:'未選 2', exact:true})).toBeVisible();
  await selection.getByRole('button', {name:'全部 2', exact:true}).click();
  await controls.getByRole('button', { name: '講解方式', exact: true }).click();
  await expect(page.getByRole('button', { name: '開始製作 Podcast' })).toBeDisabled();
  await controls.getByRole('button', { name: '選擇概念', exact: true }).click();
  const first = fixture.structure.concepts[0];
  await selection.getByRole('searchbox').fill(first.label);
  await selection.getByRole('button', { name: '選取搜尋結果', exact: true }).click();
  await expect(selection).toContainText('已選 1');
  await selection.getByRole('button', { name: `查看「${first.label}」重點` }).click();
  await expect(page.getByRole('region', { name: `${first.label}重點預覽` })).toBeVisible();
  await page.getByRole('button', { name: '關閉預覽', exact: true }).click();
  await page.getByLabel('Podcast 名稱', { exact: true }).fill('手動選材操作測試');
  expect(unnecessaryReads).toEqual([]);
  let body: any;
  await page.route(`**/v1/materials/${materialId}/podcasts`, route => {
    body = route.request().postDataJSON();
    const claims = fixture.view.episodes[0].claims.filter(c => body.concept_ids.includes(c.concept_id));
    Object.assign(fixture.view, { name: body.name, delivery: body.delivery, concept_ids: body.concept_ids, status: 'pending', episode_count: 1, completed_episodes: 0,
      episodes: [{ delivery: body.delivery, claims, script: null, audio: null }] });
    return json(route, fixture.view, 201);
  });
  await controls.getByRole('button', { name: '講解方式', exact: true }).click();
  // 影片預設不勾；勾選後才隨音訊生成。
  const videoOption = page.getByRole('checkbox', { name: /同時做教學影片/ });
  await expect(videoOption).not.toBeChecked();
  await expect(page.locator('.cards-create-summary')).toContainText('只有聲音');
  await videoOption.check();
  await page.getByRole('button', { name: '開始製作 Podcast' }).click();
  await expect(page).toHaveURL(new RegExp(`/materials/${materialId}/podcasts/${podcastId}$`));
  expect(body.concept_ids).toEqual([first.concept_id]); expect(body.delivery).toBe('solo'); expect(body).not.toHaveProperty('mode');
  expect(body.video).toBe(true);
  await expect(page.getByRole('navigation', { name: '教材導覽' }).getByRole('link', { name: '聽 Podcast', exact: true })).toHaveAttribute('aria-current', 'page');
});

for (const regions of ["chapters", "unreadable"] as const) {
  test(`podcast creation ${regions === "chapters" ? "groups concepts by chapter and a chapter checkbox selects the whole chapter" : "falls back to the plain list when regions are unreadable"}`, async ({ page }) => {
    const view = workspaceView(12);
    await mockKnowledgeMapApi(page, view);
    const ids = view.concepts.map(concept => concept.concept_id);
    await page.route(`**/v1/materials/${materialId}/knowledge-structures/*/regions`, route => regions === "unreadable"
      ? route.fulfill({ status: 500, json: { schema: "api-error/v1", request_id: sessionId, reason_code: "INTERNAL_ERROR", retryable: true, message: "Request could not be completed." } })
      : json(route, { schema: "knowledge-regions/v1", groups: [], partial: false, material_id: materialId, knowledge_structure_revision: view.knowledge_structure_revision, basis: "chapters", regions: [
        { group_id: null, region_id: "chapter:1", label: "第一章 基本結構", source_id: null, concept_ids: ids.slice(0, 5) },
        { group_id: null, region_id: "chapter:2", label: "第二章 進階操作", source_id: null, concept_ids: ids.slice(5) },
      ] }));
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto(createPath);
    const selection = page.getByRole('region', { name: '選擇 Podcast 概念' });
    await expect(selection.locator('.podcast-concept-option')).toHaveCount(12);
    if (regions === "unreadable") { await expect(selection.getByRole('checkbox', { name: /^整章選取/ })).toHaveCount(0); return; }
    const first = selection.getByRole('checkbox', { name: '整章選取：第一章 基本結構' });
    const second = selection.getByRole('checkbox', { name: '整章選取：第二章 進階操作' });
    await expect(first).toBeChecked();
    await selection.getByRole('button', { name: '取消全選', exact: true }).click();
    await expect(page.locator('.cards-create-summary strong')).toContainText('0 個概念');
    // 勾一章：選到那章全部概念；再勾另一章就是全部。
    await first.check();
    await expect(page.locator('.cards-create-summary strong')).toContainText('5 個概念');
    await expect(selection).toContainText('已選 5');
    await expect(second).not.toBeChecked();
    await second.check();
    await expect(page.locator('.cards-create-summary strong')).toContainText('12 個概念');
    await first.uncheck();
    await expect(page.locator('.cards-create-summary strong')).toContainText('7 個概念');
  });
}

test('desktop podcast creation fills the workspace while long lists and previews scroll inside it', async ({ page }) => {
  const view = workspaceView(80);
  view.concepts[0].claims[0].text = '完整條件與數值必須保留。'.repeat(100) + ' x != 0';
  await mockKnowledgeMapApi(page, view);
  for (const [width, height] of [[1920,1080], [1440,900], [1366,768], [1024,768]]) {
    await page.setViewportSize({width,height});
    await page.goto(createPath);
    const selection = page.getByRole('region', {name:'選擇 Podcast 概念'});
    const settings = page.getByRole('region', {name:'講解方式',exact:true});
    await expect(selection.locator('.podcast-concept-option')).toHaveCount(80);
    // 右欄量測整個右側面板（名稱欄加講解方式），不是裡面的講解方式區塊。
    const left = (await selection.boundingBox())!, right = (await page.locator('.podcast-side').boundingBox())!;
    // 選概念與講解設定並排在同一張階段卡片內，卡片填滿內容寬度。
    const stage = (await page.locator('.podcast-create').boundingBox())!, rail = (await page.locator('.rail').boundingBox())!;
    expect(stage.x - rail.width).toBeLessThanOrEqual(32); expect(width-stage.x-stage.width).toBeLessThanOrEqual(32);
    expect(left.x).toBeGreaterThan(stage.x); expect(right.x+right.width).toBeLessThan(stage.x+stage.width); expect(left.x+left.width).toBeLessThan(right.x);
    expect(Math.abs(left.y-right.y)).toBeLessThanOrEqual(1);
    // 步驟列獨立占一排後，矮桌面左右可同高；設定區須留在內容區內。
    expect(right.height).toBeLessThanOrEqual(left.height);
    const footer = (await page.locator('.podcast-create .tool-stage-footer').boundingBox())!;
    expect(right.y + right.height).toBeLessThanOrEqual(footer.y);
    const list = selection.locator('.podcast-concept-list');
    expect(await list.evaluate(element=>element.scrollHeight>element.clientHeight)).toBe(true);
    await selection.getByRole('button', {name:`查看「${view.concepts[0].label}」重點`,exact:true}).click();
    const preview = page.getByRole('region', {name:`${view.concepts[0].label}重點預覽`});
    await expect(preview).toContainText('x != 0');
    expect(await preview.locator('div').evaluate(element=>element.scrollHeight>element.clientHeight)).toBe(true);
    await page.getByRole('button', {name:'關閉預覽',exact:true}).click();
    await list.evaluate(element=>{element.scrollTop=element.scrollHeight;});
    await expect(selection.getByRole('button', {name:`查看「${view.concepts.at(-1)!.label}」重點`,exact:true})).toBeInViewport();
    const create = page.getByRole('button', {name:'開始製作 Podcast',exact:true});
    await expect(create).toBeInViewport(); await create.click({trial:true});
    const action = (await create.boundingBox())!, voice = (await page.getByRole('button', {name:'問小幫手',exact:true}).boundingBox())!;
    // 問答入口在教材側欄，不與底部的生成按鈕重疊。
    expect(voice.x+voice.width).toBeLessThanOrEqual(action.x);
    expect(action.y+action.height).toBeLessThan(height);
    expect(await page.evaluate(()=>document.documentElement.scrollHeight<=innerHeight+1&&document.documentElement.scrollWidth===innerWidth)).toBe(true);
  }
});

test("podcast tiles show status only while work remains and leave version notes to the player", async ({ page }) => {
  const fixture = await mockPodcasts(page);
  const done = { ...fixture.view, name: "已完成的 Podcast", episode_count: 3, completed_episodes: 3, duration_seconds: 3910, status: "ready", is_current_revision: false,
    generation: { active: false, preview_ready: true, completed_videos: 3, failed_videos: 0, expected_videos: 3 } };
  const working = { ...done, podcast_id: "88888888-8888-4888-8888-888888888888", name: "影片生成中", is_current_revision: true, status: "running", completed_episodes: 2, duration_seconds: null,
    generation: { active: true, preview_ready: false, completed_videos: 1, failed_videos: 0, expected_videos: 3 } };
  await page.route("**/v1/podcasts", route => json(route, { schema: "podcast-list/v1", podcasts: [done, working] }));
  await page.goto("/podcasts");
  // 全部完成：按鈕已是「開始收聽」，不再顯示狀態列，也不在列表標示教材新版。
  const finished = page.getByRole("article").filter({ hasText: "已完成的 Podcast" });
  await expect(finished.getByRole("button", { name: "開始收聽" })).toBeVisible();
  await expect(finished.locator(".library-state")).toHaveCount(0);
  // 封面右下角是集數加總時長（滿 60 分鐘改用小時），螢幕閱讀器另有文字。
  await expect(finished.locator(".podcast-cover i")).toHaveText("3 集 · 1 小時 5 分");
  await expect(finished.locator(".sr-only")).toHaveText("單人解說 · 3 集 · 共 1 小時 5 分");
  // 音訊還沒全部完成：不顯示會變動的總時長。
  const pending = page.getByRole("article").filter({ hasText: "影片生成中" });
  await expect(pending.locator(".podcast-cover i")).toHaveText("3 集");
  await expect(pending.locator(".library-state")).toHaveText("正在生成 · 音訊 2 / 3 集 · 影片 1 / 3 集");
});
