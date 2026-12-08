import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from 'node:fs';
import type { PodcastClaim, PodcastScript, PodcastView } from "../../src/api/contracts";
import { artifactId, materialId, runId, sessionId, structureRevision, structureView, workspaceView, mockKnowledgeMapApi, json } from "../fixtures/knowledge-map";

const podcastId = "77777777-7777-4777-8777-777777777777";
const createPath = `/materials/${materialId}/runs/${runId}/knowledge-structures/${encodeURIComponent(structureRevision)}/create-podcast`;
function beat(index: number, claim: PodcastClaim, speaker: 'host' | 'guest', text: string): PodcastScript['segments'][number] {
  return { beat_id: `beat-${index}`, title: claim.label, turns: [{ speaker, text,
    parts: [{ text, source_refs: [{ source_index: index, evidence_ids: claim.evidence.map(item => item.evidence_id) }] }],
  }] };
}

function timelineCue(segment: PodcastScript['segments'][number], index: number, id = String(index)) {
  return {
    id, start: index * 6, end: (index + 1) * 6, title: segment.title,
    text: segment.turns.map(turn => turn.text).join('\n'), evidence: [],
    turns: segment.turns.map(({ speaker, text }) => ({ speaker, text })),
    source_refs: segment.turns.map((turn, turn_index) => ({
      segment_index: index, turn_index, start: 0, end: Array.from(turn.text).length,
    })),
  };
}

async function mockPodcasts(page: Page) {
  const structure = structureView();
  await mockKnowledgeMapApi(page, structure);
  const claims = structure.concepts.map(c => ({ ...c.claims[0], concept_id: c.concept_id, label: c.label }));
  const labels = ["TCP 連線（Connection）", "TCP 三向握手 / 確認號"];
  claims.forEach((claim, i) => { claim.label = labels[i]; claim.text = "合成測試重點，保留必要的條件與數值。".repeat(20); });
  const episode = () => ({ delivery: "solo" as const, hosts: { host: "小晴" }, claims, script: null, audio: null });
  const view: PodcastView = {
    schema: "podcast/v1", run_id:runId, podcast_id: podcastId, material_id: materialId,
    material_name: "資料結構講義.pdf", knowledge_structure_revision: structureRevision,
    name: "我的 Podcast", delivery: "solo", video_enabled: true, concept_ids: claims.map(c => c.concept_id),
    status: "running", error_code: null, version: 1, created_at: "2026-10-03T00:00:00Z",
    episode_count: 3, completed_episodes: 1, duration_seconds: null as number | null, is_current_revision: true,
    source_resolver: `/v1/materials/${materialId}/knowledge-structures/${structureRevision}/evidence`,
    source_status: structure.status, excluded_pages: [], episodes: [episode(), episode(), episode()],
  };
  const script: PodcastScript = { schema: "podcast-script/v2", provider: "synthetic", segments: claims.map((c, i) => beat(i, c, "host", "這是合成的教材講解。")) };
  view.episodes[0].script = script;
  view.episodes[0].audio = { artifact_id: artifactId, sha256: "a".repeat(64), duration_seconds: 195, provider: "synthetic" };
  let exists = true;
  let conflict = false;
  const actions: unknown[] = [];
  let deletes = 0;
  const summary = () => { const { schema, episodes, source_resolver, source_status, excluded_pages, ...rest } = view; return rest; };
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/video`, route=>json(route,{schema:'podcast-video/v1',podcast_id:podcastId,episode_index:Number(new URL(route.request().url()).pathname.split('/').at(-2)),status:'unprepared',version:0,error_code:null,video:null}));
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/timeline`,route=>json(route,{schema:'api-error/v1',request_id:sessionId,reason_code:'PODCAST_TIMELINE_NOT_READY',retryable:true,message:'Request could not be completed.'},409));
  await page.route("**/v1/podcasts", route => json(route, { schema: "podcast-list/v1", podcasts: exists ? [summary()] : [] }));
  await page.route(`**/v1/podcasts/${podcastId}`, route => {
    if (route.request().method() === "DELETE") { deletes++; exists = false; return json(route, { schema: "podcast-deleted/v1", podcast_id: podcastId }); }
    return json(route, view);
  });
  await page.route(`**/v1/podcasts/${podcastId}/actions`, route => {
    const body = route.request().postDataJSON(); actions.push(body);
    if (conflict) { conflict = false; view.version++; return json(route, { schema: "api-error/v1", request_id: sessionId, reason_code: "PODCAST_CONFLICT", retryable: false, message: "Synthetic conflict" }, 409); }
    expect(body.expected_version).toBe(view.version);
    if (body.action === "rename") view.name = body.name;
    view.version++; return json(route, summary());
  });
  const material = { schema: "material-library-item/v1", material_id: materialId, source_artifact_id: artifactId,
    display_name: view.material_name, size_bytes: 100, created_at: view.created_at, head_revision: structureRevision,
    latest_attempt: null, study_sessions: [], available_structures: [{ run_id: runId, knowledge_structure_revision: structureRevision, created_at: view.created_at, status: "succeeded" }] };
  await page.route(`**/v1/materials/${materialId}`, route => json(route, material));
  await page.route("**/v1/materials", route => json(route, { schema: "material-library/v1", materials: [material] }));
  return { view, structure, script, actions, conflict: () => { conflict = true; }, deletes: () => deletes };
}

test("scripted episodes without audio keep the podcast production page readable", async ({ page }) => {
  const fixture = await mockPodcasts(page);
  fixture.view.video_enabled = false;
  fixture.view.completed_episodes = 0;
  fixture.view.episodes.forEach(episode => { episode.script = fixture.script; episode.audio = null; });
  fixture.view.generation = { active: true, completed_videos: 0, failed_videos: 0, expected_videos: 0, steps: fixture.view.episodes.flatMap((_, episode_index) => [
    { episode_index, step: "script", status: "completed", started_at: null, elapsed_seconds: null, queue_ahead: null },
    { episode_index, step: "audio", status: episode_index === 0 ? "running" : "waiting", started_at: null, elapsed_seconds: null, queue_ahead: null },
  ]) };
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
  await expect(page.getByRole("heading", { name: "正在生成 Podcast", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "第 1 / 3 集", exact: true })).toBeVisible();
  await expect(page.locator(".progress-estimate-note")).toContainText("已完成 0 / 3 集");
  await expect(page.locator(".processing-timeline")).toContainText("配音");
  await expect(page.getByRole("button", { name: "接續生成", exact: true })).toHaveCount(0);
  expect(fixture.actions).toEqual([]);
});

test("failed podcasts with partial audio show saved production progress and resume", async ({ page }) => {
  const fixture = await mockPodcasts(page);
  fixture.view.status = "failed";
  fixture.view.error_code = "PODCAST_SCRIPT_INVALID";
  fixture.view.video_enabled = false;
  fixture.view.episodes[1].script = fixture.script;
  fixture.view.generation = { active: false, completed_videos: 0, failed_videos: 0, expected_videos: 0, steps: fixture.view.episodes.flatMap((_, episode_index) => [
    { episode_index, step: "script", status: episode_index < 2 ? "completed" : "failed", started_at: null, elapsed_seconds: null, queue_ahead: null },
    { episode_index, step: "audio", status: episode_index === 0 ? "completed" : "waiting", started_at: null, elapsed_seconds: null, queue_ahead: null },
  ]) };
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
  await expect(page.getByRole("heading", { name: "Podcast 生成中斷", exact: true })).toBeVisible();
  await expect(page.locator(".progress-estimate-note")).toContainText("已完成 1 / 3 集");
  await expect(page.getByRole("button", { name: "接續生成", exact: true })).toBeEnabled();
  expect(fixture.actions).toEqual([]);
});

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

test('unfinished Podcasts show only saved progress, cancel and retry',async({page})=>{
 const fixture=await mockPodcasts(page);
 fixture.view.generation={active:true,completed_videos:0,failed_videos:0,expected_videos:3,steps:[{episode_index:0,step:'script',status:'completed',started_at:null,elapsed_seconds:12,queue_ahead:null},{episode_index:1,step:'script',status:'running',started_at:null,elapsed_seconds:12,queue_ahead:null}]};
 await page.goto(`/podcasts/${podcastId}`);
 const progress=page.getByRole('region',{name:'Podcast 生成進度'});
 await expect(progress.getByRole('heading',{name:'第 2 / 3 集'})).toBeVisible();
 await expect(progress.locator('.status-timeline .is-active')).toHaveText('寫講稿進行中');
 await expect(page.locator('video,audio,.media-playback-controls')).toHaveCount(0);
 fixture.view.episodes[1].script=fixture.script;fixture.view.generation!.steps![1].step='audio';
 await expect(progress.locator('.status-timeline .is-active')).toHaveText('配音進行中');
 fixture.view.status='cancelled';
 await expect(progress.getByRole('button',{name:'接續生成'})).toBeVisible();
 await expect(page.locator('video,audio,.media-playback-controls')).toHaveCount(0);
 await page.setViewportSize({width:390,height:844});expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(390);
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
    generation: { status: "ready", stage: "complete", completed: 2, total: 2, error_code: null, retained_original: 0, cached: 0 } };
  await page.route("**/v1/card-sets", route => json(route, { schema: "card-set-list/v1", card_sets: [card, { ...card, card_set_id: secondPodcast, material_id: otherMaterial, name: "別的教材卡組" }] }));
  await page.goto('/');
  await page.getByRole('navigation', { name: '主要導覽' }).getByRole('link', { name: 'Podcast', exact: true }).click();
  await expect(page.getByRole('navigation', { name: '主要導覽' }).getByRole('link', { name: 'Podcast', exact: true })).toHaveAttribute('aria-current', 'page');
  await expect(page.locator('.podcast-tile')).toHaveCount(2);
  await page.goto(`/materials/${materialId}/podcasts`);
  await expect(page.locator('.podcast-tile')).toHaveCount(1);
  const materialNav = page.getByRole('navigation', { name: '教材導覽' });
  await expect(materialNav.getByRole('link')).toHaveText(['知識地圖', '學習進度', '翻卡片', '聽 Podcast', '我的筆記', '找更多資料', '原始檔案', '教材設定']);
  await expect(materialNav.getByRole('link', { name: '聽 Podcast', exact: true })).toHaveAttribute('aria-current', 'page');
  await expect(page.locator('.app-shell')).toHaveClass(/is-workspace/);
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
      : json(route, { schema: "knowledge-regions/v1", material_id: materialId, knowledge_structure_revision: view.knowledge_structure_revision, basis: "chapters", regions: [
        { region_id: "chapter:1", label: "第一章 基本結構", source_id: null, concept_ids: ids.slice(0, 5) },
        { region_id: "chapter:2", label: "第二章 進階操作", source_id: null, concept_ids: ids.slice(5) },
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

test("saved dialogue transcripts keep roles and switch with the selected episode", async ({ page }) => {
  const {fixture} = await mockEpisodeVideo(page);
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/timeline`,r=>json(r,{schema:'api-error/v1',request_id:sessionId,reason_code:'PODCAST_TIMELINE_NOT_READY',retryable:true,message:'Request could not be completed.'},409));
  fixture.view.delivery = 'dialogue';
  for (const episode of fixture.view.episodes) { episode.delivery = 'dialogue'; episode.hosts = { host: '小晴', guest: '阿哲' }; }
  const claims = fixture.view.episodes[0].claims;
  fixture.view.status='ready'; fixture.view.completed_episodes=3;
  for (const e of fixture.view.episodes) { e.audio={...fixture.view.episodes[0].audio!};e.script={...fixture.script,segments:fixture.script.segments.map((s,i)=>({...s,turns:s.turns.map(t=>({...t,speaker:i?'guest':'host'}))}))}; }
  const firstTurn = '第一集：8 MB 與 8 Mb 不同。' + '這是用於驗證長逐字稿捲動的合成內容。'.repeat(60);
  const secondTurn = '第二集的說明。' + '這是另一集用於驗證閱讀位置的合成內容。'.repeat(60);
  fixture.view.episodes[0].script = { schema: 'podcast-script/v2', provider: 'synthetic', segments: [
    beat(0, claims[0], 'guest', firstTurn),
    beat(1, claims[1], 'host', '這個條件要保留。\n不能略過。'),
  ] };
  fixture.view.episodes[1].script = { schema: 'podcast-script/v2', provider: 'synthetic', segments: [
    beat(0, claims[0], 'host', '第二集的疑問。'),
    beat(1, claims[1], 'guest', secondTurn),
  ] };
  await page.goto(`/podcasts/${podcastId}`);
  const first = page.locator('.podcast-transcript');
  await expect(first.locator('.podcast-transcript-speaker')).toHaveText(['阿哲', '小晴']);
  await expect(first.locator('li p')).toHaveText([firstTurn, '這個條件要保留。\n不能略過。']);
  await page.getByRole('tab', { name: '本集重點', exact:true }).click();
  await expect(page.getByRole('tabpanel', { name: '本集重點', exact:true })).toContainText('合成測試重點');
  await page.getByRole('tab', { name: '逐字稿', exact:true }).click();
  await page.locator('#podcast-transcript-panel').evaluate(element => {element.scrollTop = element.scrollHeight;});
  expect(await page.locator('#podcast-transcript-panel').evaluate(element => element.scrollTop)).toBeGreaterThan(0);
  await page.getByRole('complementary', { name: '分集清單' }).getByRole('button').nth(1).click();
  await page.getByRole('tab',{name:'逐字稿',exact:true}).click();
  const second = page.locator('.podcast-transcript');
  await expect(second).toContainText('第二集的說明。');
  await expect(second).not.toContainText('第一集');
  expect(await page.locator('#podcast-transcript-panel').evaluate(element => element.scrollTop)).toBe(0);
  await page.getByRole('complementary', { name: '分集清單' }).getByRole('button').nth(2).click();
  await page.getByRole('tab',{name:'逐字稿',exact:true}).click();
  await expect(page.locator('.podcast-transcript')).toContainText('這是合成的教材講解。');
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});

test('an intentional media pause does not display a playback failure',async({page})=>{
 const {fixture}=await mockEpisodeVideo(page);
 for(const episode of fixture.view.episodes){episode.script=fixture.script;episode.audio=fixture.view.episodes[0].audio;}
 const wav=Buffer.alloc(44+48000);wav.write('RIFF');wav.writeUInt32LE(wav.length-8,4);wav.write('WAVEfmt ',8);wav.writeUInt32LE(16,16);wav.writeUInt16LE(1,20);wav.writeUInt16LE(1,22);wav.writeUInt32LE(24000,24);wav.writeUInt32LE(48000,28);wav.writeUInt16LE(2,32);wav.writeUInt16LE(16,34);wav.write('data',36);wav.writeUInt32LE(wav.length-44,40);
 await page.route(`**/v1/podcasts/${podcastId}/episodes/*/audio`,r=>r.fulfill({status:200,contentType:'audio/wav',body:wav}));
 await page.goto(`/podcasts/${podcastId}`);await page.getByRole('button',{name:'播放',exact:true}).waitFor();
 await page.locator('video').evaluate((a:HTMLAudioElement)=>{a.play=()=>Promise.reject(new DOMException('intentional pause','AbortError'));});
 await page.getByRole('button',{name:'播放',exact:true}).click();await page.waitForTimeout(150);
 await expect(page.getByText('暫時無法播放，請按播放重試。')).toHaveCount(0);
 await page.locator('video').evaluate((a:HTMLAudioElement)=>{a.play=()=>Promise.reject(new DOMException('blocked playback','NotAllowedError'));});
 await page.getByRole('button',{name:'播放',exact:true}).click();await expect(page.getByText('暫時無法播放，請按播放重試。')).toBeVisible();
});


// 合成純色MP4僅驗證播放與來源切換，不代表模型內容品質。
async function mockEpisodeVideo(page:Page, initial:'ready'|'pending'|'failed'='ready') {
  const fixture=await mockPodcasts(page);fixture.view.status='ready';fixture.view.completed_episodes=3;
  const videoScript: PodcastScript = { ...fixture.script, segments: [
    beat(0, fixture.view.episodes[0].claims[0], 'host', '這是前半段的講解。'),
    beat(1, fixture.view.episodes[0].claims[1], 'host', '這是後半段的講解。'),
  ] };
  for(const e of fixture.view.episodes){e.script=videoScript;e.audio={...fixture.view.episodes[0].audio!,duration_seconds:12};}
  const wav=Buffer.alloc(44+24000*12*2);wav.write('RIFF');wav.writeUInt32LE(wav.length-8,4);wav.write('WAVEfmt ',8);wav.writeUInt32LE(16,16);wav.writeUInt16LE(1,20);wav.writeUInt16LE(1,22);wav.writeUInt32LE(24000,24);wav.writeUInt32LE(48000,28);wav.writeUInt16LE(2,32);wav.writeUInt16LE(16,34);wav.write('data',36);wav.writeUInt32LE(wav.length-44,40);
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/audio`,r=>r.fulfill({status:200,contentType:'audio/wav',body:wav}));
  const setGeneration = (ready:boolean) => { fixture.view.generation={active:!ready,preview_ready:ready,retryable_videos:initial==='failed'&&!ready,completed_videos:ready?3:1,failed_videos:initial==='failed'&&!ready?1:0,expected_videos:3}; };
  setGeneration(initial==='ready');
  let status:string=initial,version=1;
  const actions:string[]=[];
  const value=(index=0)=>({schema:'podcast-video/v1',podcast_id:podcastId,episode_index:index,status,version,error_code:status==='failed'?'VIDEO_LAYOUT_INVALID':null,
    video:status==='ready'?{audio_sha256:'a'.repeat(64),script_sha256:'c'.repeat(64),artifact_id:artifactId,sha256:'d'.repeat(64),width:1920,height:1080,fps:60,duration:12,pages:[{title:'前半說明',start:0,end:6},{title:'後半說明',start:6,end:12}]}:null});
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/video`,r=>json(r,value(Number(new URL(r.request().url()).pathname.split('/').at(-2)))));
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/video/actions`,r=>{actions.push(r.request().postDataJSON().action);status=actions.at(-1)==='cancel'?'cancelled':'pending';version++;return json(r,value())});
  const mp4=readFileSync(new URL('../fixtures/podcast-video.mp4',import.meta.url));
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/video/media`,r=>{
    const m=r.request().headers()['range']?.match(/bytes=(\d+)-(\d*)/),start=m?Number(m[1]):0,end=m?.[2]?Math.min(Number(m[2]),mp4.length-1):mp4.length-1;
    return r.fulfill({status:m?206:200,contentType:'video/mp4',headers:{'Accept-Ranges':'bytes',...(m?{'Content-Range':`bytes ${start}-${end}/${mp4.length}`}:{})},body:mp4.subarray(start,end+1)});
  });
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/timeline`,r=>{
    const index=Number(new URL(r.request().url()).pathname.split('/').at(-2));
    return json(r,{schema:'podcast-transcript-timeline/v1',podcast_id:podcastId,episode_index:index,audio_sha256:'a'.repeat(64),script_sha256:'c'.repeat(64),source_resolver:fixture.view.source_resolver,
      segments:fixture.view.episodes[index].script!.segments.map((segment,i)=>timelineCue(segment,i, i ? 'b' : 'a'))});
  });
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/subtitles`,r=>r.fulfill({contentType:'text/vtt',body:'WEBVTT\n\n00:00:00.000 --> 00:00:06.000\n前半段\n\n00:00:06.000 --> 00:00:12.000\n後半段\n'}));
  return {fixture,actions,ready:()=>{status='ready';version++;setGeneration(true)}};
}

test('timeline still aligning after audio completes keeps waiting, then shows timed transcript',async({page})=>{
  await mockEpisodeVideo(page);
  let aligned=false;
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/timeline`,r=>aligned
    ?r.fallback()
    :json(r,{schema:'api-error/v1',request_id:sessionId,reason_code:'PODCAST_TIMELINE_NOT_READY',retryable:true,message:'Request could not be completed.'},409));
  await page.goto(`/podcasts/${podcastId}`);
  const transcript=page.getByRole('tabpanel',{name:'逐字稿',exact:true});
  await expect(transcript).toContainText('時間軸尚未準備完成');
  await expect(transcript.getByRole('alert')).toHaveCount(0);
  aligned=true;
  await expect(transcript.getByRole('button',{name:/前半段/})).toBeVisible();
  await expect(transcript.getByRole('alert')).toHaveCount(0);
});

for (const [reason,message] of [
  ['PODCAST_TIMELINE_UNAVAILABLE','這一集的時間軸無法使用。'],
  ['PODCAST_TIMELINE_SOURCE_MISMATCH','時間軸與本集原稿、音訊或來源不一致。'],
] as const) test(`timeline ${reason} shows an error instead of polling`,async({page})=>{
  await mockEpisodeVideo(page);
  let reads=0;
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/timeline`,r=>{reads++;return json(r,{schema:'api-error/v1',request_id:sessionId,reason_code:reason,retryable:false,message:'Request could not be completed.'},409)});
  await page.goto(`/podcasts/${podcastId}`);
  await expect(page.getByRole('tabpanel',{name:'逐字稿',exact:true}).getByRole('alert')).toHaveText(message);
  const settled=reads;await page.waitForTimeout(2500);
  expect(reads).toBe(settled);
});

test('formal video player shares controls, transcript seek, pages and logout boundary',async({page})=>{
  await mockEpisodeVideo(page);
  await page.goto(`/podcasts/${podcastId}`);
  const video=page.locator('video');await expect(video).toHaveCount(1);await expect(page.locator('audio')).toHaveCount(0);
  await expect(page.getByRole('button',{name:'播放',exact:true})).toBeEnabled();
  const display=(await page.locator('.media-display').boundingBox())!,controls=(await page.locator('.media-playback-controls').boundingBox())!;
  // 有影片時控制列比照 YouTube 疊在影片底部，不另占一排。
  expect(controls.y+controls.height).toBeLessThanOrEqual(display.y+display.height+1);
  await page.getByRole('tab',{name:'章節',exact:true}).click();
  await page.getByRole('navigation',{name:'本集章節'}).getByRole('button',{name:/後半說明/}).click();
  await expect.poll(()=>video.evaluate((v:HTMLVideoElement)=>v.currentTime)).toBeCloseTo(6,1);
  await page.getByRole('tab',{name:'逐字稿',exact:true}).click();
  const transcript=page.getByRole('tabpanel',{name:'逐字稿',exact:true});
  await expect(transcript.getByRole('button',{name:/後半段/})).toHaveAttribute('aria-current','true');
  await transcript.getByRole('button',{name:/前半段/}).click();await page.getByRole('button',{name:'播放',exact:true}).click();
  await expect.poll(()=>video.evaluate((v:HTMLVideoElement)=>v.currentTime)).toBeGreaterThan(.2);
  await page.getByRole('button',{name:'播放設定',exact:true}).click();await page.getByRole('button',{name:'1.5',exact:true}).click();
  expect(await video.evaluate((v:HTMLVideoElement)=>v.playbackRate)).toBe(1.5);
  await page.setViewportSize({width:390,height:844});expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(390);
  await page.getByRole('button',{name:'播放設定',exact:true}).click();await page.getByRole('button',{name:'全螢幕',exact:true}).click();
  await expect.poll(()=>page.evaluate(()=>document.fullscreenElement?.classList.contains('media-viewport'))).toBe(true);
  await page.getByRole('button',{name:'退出全螢幕',exact:true}).click();
  // 另一分頁切換帳號時，立即清除私人內容。
  await page.evaluate(() => { const channel = new BroadcastChannel("studydy-account"); channel.postMessage("identity-changed"); channel.close(); });await expect(page.locator('video')).toHaveCount(0);
});

test('preview waits for every video and audio, including direct links',async({page})=>{
  const mock=await mockEpisodeVideo(page,'pending');await page.goto(`/podcasts/${podcastId}`);
  await expect(page.getByRole('region',{name:'Podcast 生成進度'})).toBeVisible();
  await expect(page.locator('video,audio,.podcast-watch-layout')).toHaveCount(0);
  await expect(page.getByRole('heading', {name:'整體進度',exact:true})).toBeVisible();
  await expect(page.getByText('已完成 0 / 3 集；全部完成後對齊字幕並開啟預覽。', {exact:true})).toBeVisible();
  mock.ready();
  await expect(page.locator('video')).toHaveCount(1);
  await expect(page.locator('audio')).toHaveCount(0);
  await expect(page.getByRole('region',{name:'Podcast 生成進度'})).toHaveCount(0);
});

test('audio-only podcast plays audio in the same player without video progress',async({page})=>{
  const {fixture}=await mockEpisodeVideo(page);
  fixture.view.video_enabled=false;
  fixture.view.generation={active:false,preview_ready:true,retryable_videos:false,completed_videos:0,failed_videos:0,expected_videos:0};
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/video`,r=>json(r,{schema:'podcast-video/v1',podcast_id:podcastId,episode_index:Number(new URL(r.request().url()).pathname.split('/').at(-2)),status:'unprepared',version:0,error_code:null,video:null}));
  await page.goto(`/podcasts/${podcastId}`);
  const media=page.locator('video');
  await expect(media).toHaveAttribute('src',new RegExp(`/v1/podcasts/${podcastId}/episodes/0/audio$`));
  await expect(page.getByRole('button',{name:'播放',exact:true})).toBeEnabled();
  await expect(page.getByRole('region',{name:'Podcast 生成進度'})).toHaveCount(0);
  await expect(page.getByRole('button',{name:'刪除本集影片'})).toHaveCount(0);
  await expect(page.getByRole('button',{name:'全螢幕',exact:true})).toHaveCount(0);
  // 逐字稿時間軸不依賴影片。
  await expect(page.getByRole('tabpanel',{name:'逐字稿',exact:true}).getByRole('button',{name:/前半段/})).toBeVisible();
  await page.goto('/podcasts');
  await expect(page.getByRole('button',{name:'開始收聽'})).toBeVisible();
  await expect(page.getByText(/影片 \d+ \/ \d+ 集/)).toHaveCount(0);
});

test('audio-only subtitles recover after alignment without resetting playback',async({page})=>{
  const {fixture}=await mockEpisodeVideo(page);
  fixture.view.video_enabled=false;
  fixture.view.generation={active:false,preview_ready:true,retryable_videos:false,completed_videos:0,failed_videos:0,expected_videos:0};
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/video`,r=>json(r,{schema:'podcast-video/v1',podcast_id:podcastId,episode_index:0,status:'unprepared',version:0,error_code:null,video:null}));
  let aligned=false,subtitleReads=0,timelineReads=0;
  const pending={schema:'api-error/v1',request_id:sessionId,reason_code:'PODCAST_TIMELINE_NOT_READY',retryable:true,message:'Request could not be completed.'};
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/timeline`,route=>{
    timelineReads++;
    return aligned?route.fallback():json(route,pending,409);
  });
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/subtitles`,route=>{
    subtitleReads++;
    return aligned?route.fallback():json(route,pending,409);
  });
  await page.goto(`/podcasts/${podcastId}`);
  const media=page.locator('video'),track=media.locator('track');
  await expect.poll(()=>track.evaluate((value:HTMLTrackElement)=>value.readyState)).toBe(3);
  await media.evaluate((value:HTMLVideoElement)=>{value.muted=true;return value.play()});
  await expect.poll(()=>media.evaluate((value:HTMLVideoElement)=>value.currentTime)).toBeGreaterThan(.2);
  const before=await media.evaluate((value:HTMLVideoElement)=>value.currentTime);
  aligned=true;
  await expect.poll(()=>track.evaluate((value:HTMLTrackElement)=>value.readyState)).toBe(2);
  await expect(page.locator('.media-subtitles')).toContainText(/前半段|後半段/);
  expect(await media.evaluate((value:HTMLVideoElement)=>value.currentTime)).toBeGreaterThan(before);
  expect(await media.evaluate((value:HTMLVideoElement)=>value.paused)).toBe(false);
  expect(subtitleReads).toBe(2);
  const settled=timelineReads;
  await page.waitForTimeout(2500);
  expect(timelineReads).toBe(settled);
  expect(subtitleReads).toBe(2);
});

test('deleting one episode video keeps its audio, transcript and other episodes',async({page})=>{
  await mockEpisodeVideo(page);
  const removed=new Set<number>();const deletes:string[]=[];
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/video`,r=>{
    const index=Number(new URL(r.request().url()).pathname.split('/').at(-2));
    if(r.request().method()==='DELETE'){deletes.push(`${index}:${r.request().headers().origin??''}`);removed.add(index);}
    if(!removed.has(index))return r.fallback();
    return json(r,{schema:'podcast-video/v1',podcast_id:podcastId,episode_index:index,status:'removed',version:3,error_code:null,video:null});
  });
  await page.goto(`/podcasts/${podcastId}`);
  const media=page.locator('video');
  await expect(media).toHaveAttribute('src',/\/episodes\/0\/video\/media$/);
  await page.getByRole('button',{name:'刪除本集影片'}).click();
  const confirm=page.getByRole('group',{name:'刪除影片確認'});
  await expect(confirm).toContainText('音訊、逐字稿與收聽進度都會保留');
  await confirm.getByRole('button',{name:'保留影片'}).click();
  expect(deletes).toEqual([]);
  await page.getByRole('button',{name:'刪除本集影片'}).click();
  await page.getByRole('group',{name:'刪除影片確認'}).getByRole('button',{name:'刪除影片'}).click();
  await expect(media).toHaveAttribute('src',/\/episodes\/0\/audio$/);
  expect(deletes).toHaveLength(1);expect(deletes[0]).toMatch(/^0:http/);
  await expect(page.getByRole('button',{name:'刪除本集影片'})).toHaveCount(0);
  await expect(page.getByRole('tabpanel',{name:'逐字稿',exact:true}).getByRole('button',{name:/前半段/})).toBeVisible();
  await page.getByRole('navigation',{name:'分集清單'}).or(page.getByRole('complementary',{name:'分集清單'})).getByRole('button').nth(1).click();
  await page.getByRole('tab',{name:'逐字稿',exact:true}).click();
  await expect(media).toHaveAttribute('src',/\/episodes\/1\/video\/media$/);
});

test('a ready episode video can be deleted while other episodes are still preparing',async({page})=>{
  const {fixture}=await mockEpisodeVideo(page,'pending');
  const deletes:number[]=[];let removed=false;
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/video`,r=>{
    const index=Number(new URL(r.request().url()).pathname.split('/').at(-2));
    if(r.request().method()==='DELETE'){deletes.push(index);removed=true;}
    const ready=index===0&&!removed;
    return json(r,{schema:'podcast-video/v1',podcast_id:podcastId,episode_index:index,status:ready?'ready':index===0?'removed':'pending',version:2,error_code:null,
      video:ready?{audio_sha256:'a'.repeat(64),script_sha256:'c'.repeat(64),artifact_id:artifactId,sha256:'d'.repeat(64),width:1920,height:1080,fps:60,duration:12,pages:[]}:null});
  });
  await page.goto(`/podcasts/${podcastId}`);
  await expect(page.getByRole('region',{name:'Podcast 生成進度'})).toBeVisible();
  await page.getByRole('button',{name:'刪除本集影片'}).click();
  await page.getByRole('group',{name:'刪除影片確認'}).getByRole('button',{name:'刪除影片'}).click();
  await expect(page.getByRole('button',{name:'刪除本集影片'})).toHaveCount(0);
  expect(deletes).toEqual([0]);
  // 其他仍在製作的分集沒有刪除入口。
  await page.getByLabel('匯出集數').selectOption('1');
  await expect(page.getByRole('button',{name:'刪除本集影片'})).toHaveCount(0);
  expect(fixture.view.generation?.preview_ready).toBe(false);
});

test('video progress counts only episodes that will have a video',async({page})=>{
  const {fixture}=await mockEpisodeVideo(page,'pending');
  // 影片取消後仍可接續，已刪除的分集不計入進度。
  fixture.view.generation={active:false,preview_ready:false,retryable_videos:true,completed_videos:1,failed_videos:0,expected_videos:2};
  await page.goto(`/podcasts/${podcastId}`);
  await expect(page.getByRole('heading',{name:'整體進度'})).toBeVisible();
  await expect(page.getByRole('button',{name:'接續生成'})).toBeVisible();
  await page.goto('/podcasts');
  await expect(page.getByText(/影片 1 \/ 2 集/)).toBeVisible();
  // 影片取消後顯示接續操作，完成前不開放播放。
  await expect(page.getByText('影片尚未完成，請按「接續生成」',{exact:false})).toBeVisible();
  await expect(page.getByText('可以播放',{exact:false})).toHaveCount(0);
  await expect(page.getByRole('button',{name:'查看進度'})).toBeVisible();
});

test('cancelling video preparation confirms deletion of the whole podcast',async({page})=>{
  const mock=await mockEpisodeVideo(page,'failed');await page.goto(`/podcasts/${podcastId}`);
  await expect(page.getByText('1 集影片生成失敗；接續生成會保留已完成的影音。')).toBeVisible();
  await expect(page.locator('audio,video')).toHaveCount(0);
  await page.getByRole('button',{name:'接續生成',exact:true}).click();
  await expect(page.getByRole('button',{name:'取消並刪除',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'取消並刪除',exact:true}).click();
  await expect(page.getByRole('group',{name:'取消並刪除 Podcast 確認'})).toContainText('已產生的講稿、音訊與影片也會刪除');
  expect(mock.fixture.deletes()).toBe(0);
  await page.getByRole('button',{name:'取消並刪除',exact:true}).click();
  await expect(page.getByRole('heading',{name:'讓教材說給你聽'})).toBeVisible();
  expect(mock.fixture.actions).toEqual([expect.objectContaining({action:'retry'})]);expect(mock.fixture.deletes()).toBe(1);
  await expect(page.locator('audio,video')).toHaveCount(0);
});

test('full dialogue video keeps both speakers inside a shared cue and seeks across turns',async({page})=>{
  const mock=await mockEpisodeVideo(page);
  mock.fixture.view.delivery='dialogue';
  for(const episode of mock.fixture.view.episodes){
    episode.delivery='dialogue';episode.hosts={host:'小晴',guest:'阿哲'};
    const first = beat(0, episode.claims[0], 'host', '為什麼需要這個條件？');
    first.turns.push(beat(0, episode.claims[0], 'guest', '條件決定這個觀念的適用範圍。').turns[0]);
    episode.script={schema:'podcast-script/v2',provider:'synthetic',
      segments:[{...first,title:'提問與說明'},
        {...beat(1, episode.claims[1], 'guest', '接著確認來源中的另一個限制。'),title:'下一個重點'}]};
  }
  await page.goto(`/podcasts/${podcastId}`);
  const transcript=page.getByRole('tabpanel',{name:'逐字稿',exact:true}),first=transcript.getByRole('button',{name:/為什麼需要/}),second=transcript.getByRole('button',{name:/接著確認/});
  await expect(first.locator('small')).toHaveText(['小晴','阿哲']);
  await expect(second.locator('small')).toHaveText(['阿哲']);
  await expect(first).toBeEnabled();await second.click();
  await expect.poll(()=>page.locator('video').evaluate((v:HTMLVideoElement)=>v.currentTime)).toBeCloseTo(6,1);
  await expect(second).toHaveAttribute('aria-current','true');
  await first.click();await expect(first).toHaveAttribute('aria-current','true');
  await page.getByRole('button',{name:'播放',exact:true}).click();
  await expect.poll(()=>page.locator('video').evaluate((v:HTMLVideoElement)=>v.currentTime)).toBeGreaterThan(.2);
});

async function mockTeachingBeats(page:Page) {
  const mock=await mockEpisodeVideo(page);const view=mock.fixture.view;
  view.episodes=view.episodes.slice(0,1);view.episode_count=view.completed_episodes=1;view.is_current_revision=false;
  view.generation!.completed_videos=view.generation!.expected_videos=1;
  const e=view.episodes[0],texts=['第一個來源說明必要的條件。','第二個來源比較不同的結果。'];
  e.script_sha256='c'.repeat(64);
  e.script={schema:'podcast-script/v2',provider:'synthetic',review:{correctness:{passed:true,reason:'fixture'},teaching_quality:{passed:true,reason:'fixture'}},
    segments:[{beat_id:'beat-0',title:'比較必要條件',turns:[{speaker:'host',text:texts.join(''),parts:texts.map((text,i)=>({text,source_refs:[{source_index:i,evidence_ids:e.claims[i].evidence.map(e=>e.evidence_id)}]}))}]}]};
  const timeline={schema:'podcast-transcript-timeline/v1',podcast_id:podcastId,episode_index:0,audio_sha256:'a'.repeat(64),script_sha256:e.script_sha256,source_resolver:view.source_resolver,
    segments:texts.map((text,i)=>({id:`cue-${i}`,title:`比較 ${i+1}`,start:i*6,end:(i+1)*6,text,turns:[{speaker:'host',text}],evidence:e.claims[i].evidence,
      source_refs:[{segment_index:0,turn_index:0,start:i?texts[0].length:0,end:i?texts.join('').length:texts[0].length}]}))};
  await page.route(`**/v1/podcasts/${podcastId}/episodes/0/timeline`,r=>json(r,timeline));
  return {view,timeline};
}

test('Podcast keeps teaching transcript and removes retired interaction surfaces',async({page})=>{
  await mockTeachingBeats(page);
  await page.goto(`/podcasts/${podcastId}`);
  await expect(page.getByRole('tabpanel',{name:'逐字稿',exact:true})).toContainText('第二個來源比較');
  for(const name of ['問目前播放這一段','問這一段','查看這段來源','同步圖卡','檢測 Podcast 涵蓋的概念']) await expect(page.getByText(name,{exact:true})).toHaveCount(0);
  await expect(page.locator('video track')).toHaveCount(1);
  await expect(page.locator('.podcast-companion-stack')).toHaveCount(1);
  await expect(page.getByRole('tab',{name:'章節',exact:true})).toBeVisible();
  await expect(page.getByRole('tab',{name:'逐字稿',exact:true})).toHaveAttribute('aria-selected','true');
  await expect(page.getByRole('tabpanel',{name:'本集重點',exact:true})).toHaveCount(0);
});

test('video surface toggles once and controls recover from idle with keyboard and pointer',async({page})=>{
  await mockEpisodeVideo(page);await page.goto(`/podcasts/${podcastId}`);
  const video=page.locator('video'), display=page.locator('.media-display'), viewport=page.locator('.media-viewport');
  await expect(page.getByRole('button',{name:'播放',exact:true})).toBeEnabled();
  await display.click({position:{x:80,y:30}});
  await expect.poll(()=>video.evaluate((v:HTMLVideoElement)=>v.paused)).toBe(false);
  await expect(viewport).toHaveClass(/controls-idle/);
  await display.hover({position:{x:90,y:40}});await expect(viewport).not.toHaveClass(/controls-idle/);
  await display.click({position:{x:80,y:30}});await expect.poll(()=>video.evaluate((v:HTMLVideoElement)=>v.paused)).toBe(true);
  await page.getByRole('button',{name:'播放',exact:true}).click();await expect.poll(()=>video.evaluate((v:HTMLVideoElement)=>v.paused)).toBe(false);
  await viewport.focus();await page.keyboard.press('Space');await expect.poll(()=>video.evaluate((v:HTMLVideoElement)=>v.paused)).toBe(true);
  await page.keyboard.press('Tab');await expect(viewport).not.toHaveClass(/controls-idle/);
  await page.setViewportSize({width:390,height:844});expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(390);
});

test.describe('touch playback',()=>{
 test.use({hasTouch:true,isMobile:true,viewport:{width:390,height:844}});
 // 控制列在影片內，閒置收起；點影片仍可暫停並喚回操作。
 test('taps toggle once and reveal overlay controls after idle',async({page})=>{
  // 時鐘照常走，快轉越過 2.5 秒閒置計時，不必真的等待。
  await page.clock.install();
  await mockEpisodeVideo(page);await page.goto(`/podcasts/${podcastId}`);
  const video=page.locator('video'),controls=page.locator('.media-playback-controls');
  await expect(page.getByRole('button',{name:'播放',exact:true})).toBeEnabled();
  await page.getByRole('button',{name:'播放',exact:true}).tap();
  await expect.poll(()=>video.evaluate((v:HTMLVideoElement)=>v.paused)).toBe(false);
  await page.clock.fastForward(2800);
  await expect(controls).toHaveCSS('opacity','0');
  // 教材內沒有手機底部導覽，影片內控制列可喚回操作。
  await expect(page.getByRole('navigation',{name:'手機導覽'})).toBeHidden();
  const dockBox=(await page.locator('.media-viewport').boundingBox())!;
  expect(dockBox.y+dockBox.height).toBeLessThanOrEqual(844-8);
  const display=(await page.locator('.media-display').boundingBox())!;
  await page.touchscreen.tap(display.x+80,display.y+20);
  await expect.poll(()=>video.evaluate((v:HTMLVideoElement)=>v.paused)).toBe(true);
  await expect(controls).toHaveCSS('opacity','1');
  await page.getByLabel('播放進度',{exact:true}).fill('0');
  await page.getByRole('button',{name:'播放設定',exact:true}).tap();
  await expect(page.getByRole('group',{name:'播放設定選單'}).getByLabel('自動播放下一集')).toBeVisible();
  await page.getByRole('slider',{name:'播放速度',exact:true}).fill('0.5');
  expect(await video.evaluate((v:HTMLVideoElement)=>v.playbackRate)).toBe(0.5);
  await page.getByLabel('設定音量',{exact:true}).fill('0.5');
  expect(await video.evaluate((v:HTMLVideoElement)=>v.volume)).toBe(0.5);
  await page.getByRole('button',{name:'前進 10 秒',exact:true}).tap();
  await expect.poll(()=>video.evaluate((v:HTMLVideoElement)=>v.currentTime)).toBeCloseTo(10,0);
  await page.getByRole('button',{name:'後退 10 秒',exact:true}).tap();
  expect(await video.evaluate((v:HTMLVideoElement)=>v.paused)).toBe(true);
  await page.getByRole('button',{name:'播放設定',exact:true}).tap();
  const track=(await page.getByLabel('播放進度',{exact:true}).boundingBox())!;
  await page.touchscreen.tap(track.x+track.width/2,track.y+track.height/2);
  await expect.poll(()=>video.evaluate((v:HTMLVideoElement)=>v.currentTime)).toBeCloseTo(6,0);
  await page.getByRole('button',{name:'下一集',exact:true}).tap();
  await expect(page.getByRole('region',{name:'第 2 集播放器'})).toBeVisible();
  const frame=(await page.locator('.media-viewport').boundingBox())!;
  for(const button of await page.locator('.media-controls button:visible').all()) {
    const box=(await button.boundingBox())!;
    expect(box.width).toBeGreaterThanOrEqual(40);
    expect(box.x+box.width).toBeLessThanOrEqual(frame.x+frame.width);
  }
 });
});

// 影片維持16:9；下方控制列維持一列。
test('video keeps 16:9 and the overlay controls stay one compact row at desktop, laptop and mobile widths', async ({ page }) => {
  await mockEpisodeVideo(page);
  await page.goto(`/podcasts/${podcastId}`);
  await expect(page.getByRole('button', { name: '播放', exact: true })).toBeEnabled();
  for (const [width, height] of [[1920, 1080], [1366, 768], [390, 844]]) {
    await page.setViewportSize({ width, height });
    const viewport = page.locator('.media-viewport');
    const frame = (await page.locator('.media-viewport').boundingBox())!;
    const display = (await page.locator('.media-display').boundingBox())!;
    const video = (await viewport.boundingBox())!;
    const controls = (await page.locator('.media-playback-controls').boundingBox())!;
    expect(display.width / display.height).toBeCloseTo(16 / 9, 2);
    expect(display.height).toBeCloseTo(video.height, 0);
    await expect(page.locator('.media-playback-controls')).toHaveCSS('position', 'absolute');
    await expect(page.locator('.podcast-episodes [aria-current="true"] .podcast-episode-number')).toHaveText('01');
    expect(controls.y + controls.height).toBeLessThanOrEqual(height);
    expect(controls.height).toBeLessThanOrEqual(110);
    const play = (await page.getByRole('button', { name: '播放', exact: true }).boundingBox())!;
    const time = (await page.locator('.media-time').boundingBox())!;
    const fullscreen = (await page.getByRole('button', { name: '全螢幕', exact: true }).boundingBox())!;
    expect(play.x).toBeLessThan(time.x);
    expect(time.x + time.width).toBeLessThanOrEqual(fullscreen.x);
    expect(play.y).toBeCloseTo(fullscreen.y, 0);
    for (const button of await page.locator('.media-controls button:visible').all()) {
      const box = (await button.boundingBox())!;
      expect(box.width).toBeGreaterThanOrEqual(40);
      expect(box.height).toBeGreaterThanOrEqual(40);
      expect(box.x + box.width).toBeLessThanOrEqual(frame.x + frame.width);
    }
    await expect(page.locator('.media-time')).toHaveText(/\d+:\d{2} \/ \d+:\d{2}/);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.getByRole('button', { name: '播放設定', exact: true }).click();
    // 設定選單從播放列向上展開，整個留在畫面內。
    const menu = (await page.getByRole('group', { name: '播放設定選單' }).boundingBox())!;
    expect(menu.y).toBeGreaterThanOrEqual(0);
    expect(menu.y + menu.height).toBeLessThanOrEqual(frame.y + frame.height);
    expect(menu.x).toBeGreaterThanOrEqual(frame.x);
    expect(menu.x + menu.width).toBeLessThanOrEqual(frame.x + frame.width);
    await page.keyboard.press('Escape');
  }
});

test('overlay timeline, volume, speeds, episode navigation and fullscreen preserve media state', async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await mockEpisodeVideo(page);
  await page.goto(`/podcasts/${podcastId}`);
  const video = page.locator('video');
  const viewport = page.locator('.media-viewport');
  await expect(page.getByRole('button', { name: '播放', exact: true })).toBeEnabled();
  await page.getByRole('slider', { name: '播放進度', exact: true }).fill('3.5');
  await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.currentTime)).toBeCloseTo(3.5, 1);
  expect(await video.evaluate((v: HTMLVideoElement) => v.paused)).toBe(true);
  await expect.poll(() => page.evaluate(key => JSON.parse(localStorage.getItem(key) ?? 'null')?.time, `studydy.podcast.position:${sessionId}:${podcastId}`)).toBeCloseTo(3.5, 1);
  await page.reload();
  await expect(page.getByRole('button', { name: '播放', exact: true })).toBeEnabled();
  await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.currentTime)).toBeCloseTo(3.5, 1);
  await expect(page.getByRole('button', { name: '上一集', exact: true })).toHaveCount(0);
  await page.getByRole('slider', { name: '音量', exact: true }).fill('0.35');
  expect(await video.evaluate((v: HTMLVideoElement) => v.volume)).toBeCloseTo(0.35);
  await page.getByRole('button', { name: '靜音', exact: true }).click();
  expect(await video.evaluate((v: HTMLVideoElement) => v.muted)).toBe(true);
  await page.getByRole('button', { name: '取消靜音', exact: true }).click();
  // 速度選單比照 YouTube：選了常用速度或按加減後選單保留，可連續調整。
  await page.getByRole('button', { name: '播放設定', exact: true }).click();
  for (const [label, rate] of [['0.75', 0.75], ['1.0 正常', 1], ['2.0', 2]] as const) {
    await page.getByRole('button', { name: label, exact: true }).click();
    expect(await video.evaluate((v: HTMLVideoElement) => v.playbackRate)).toBe(rate);
    expect(await video.evaluate((v: HTMLVideoElement) => v.paused)).toBe(true);
  }
  await page.getByRole('button', { name: '減慢', exact: true }).click();
  await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.playbackRate)).toBeCloseTo(1.95);
  await page.getByRole('button', { name: '1.0 正常', exact: true }).click();
  await page.getByRole('button', { name: '播放設定', exact: true }).click();
  await viewport.focus();
  await page.keyboard.press('ArrowLeft');
  await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.currentTime)).toBe(0);
  await page.keyboard.press('ArrowRight');
  await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.currentTime)).toBeCloseTo(5, 1);
  await page.getByRole('button', { name: '下一集', exact: true }).click();
  await expect(page.getByRole('region', { name: '第 2 集播放器' })).toBeVisible();
  await expect(page.getByRole('button', { name: '上一集', exact: true })).toBeVisible();
  await page.getByRole('button', { name: '上一集', exact: true }).click();
  await expect(page.getByRole('region', { name: '第 1 集播放器' })).toBeVisible();
  await expect(page.getByRole('button', { name: '暫停', exact: true })).toBeEnabled();
  await page.getByRole('button', { name: '暫停', exact: true }).click();
  await page.getByRole('slider', { name: '播放進度', exact: true }).fill('1');
  await page.getByRole('button', { name: '全螢幕', exact: true }).click();
  await expect.poll(() => page.evaluate(() => !!document.fullscreenElement)).toBe(true);
  expect(await video.evaluate((v: HTMLVideoElement) => v.paused)).toBe(true);
  expect(await video.evaluate((v: HTMLVideoElement) => v.currentTime)).toBeCloseTo(1, 1);
  await page.getByRole('button', { name: '播放', exact: true }).click();
  await expect(page.locator('.media-playback-controls')).toHaveCSS('opacity', '0');
  await viewport.hover({ position: { x: 100, y: 100 } });
  await expect(page.locator('.media-playback-controls')).toHaveCSS('opacity', '1');
  await page.getByRole('button', { name: '退出全螢幕', exact: true }).click();
  await expect.poll(() => page.evaluate(() => !document.fullscreenElement)).toBe(true);
});

// 平時播放列常駐在畫面底部，播放中、開選單或拖曳進度時都不隱藏，也不改變影片高度。
test('inline controls stay visible while playing, with the menu open or while dragging a timeline', async ({ page }) => {
  // 時鐘照常走，快轉越過 2.5 秒閒置計時，不必真的等待。
  await page.clock.install();
  await mockEpisodeVideo(page);
  await page.goto(`/podcasts/${podcastId}`);
  const video = page.locator('video'), controls = page.locator('.media-playback-controls'), viewport = page.locator('.media-viewport');
  await expect(page.getByRole('button', { name: '播放', exact: true })).toBeEnabled();
  const frame = (await viewport.boundingBox())!;
  await page.getByRole('button', { name: '播放', exact: true }).click();
  await page.clock.fastForward(2800);
  await expect(controls).toHaveCSS('opacity', '1');
  expect(await video.evaluate((v: HTMLVideoElement) => v.paused)).toBe(false);
  await page.getByRole('button', { name: '播放設定', exact: true }).click();
  await page.clock.fastForward(2800);
  await expect(controls).toHaveCSS('opacity', '1');
  await page.keyboard.press('Escape');
  const timeline = page.getByRole('slider', { name: '播放進度', exact: true });
  const track = (await timeline.boundingBox())!;
  await page.mouse.move(track.x + 20, track.y + track.height / 2);
  await page.mouse.down();
  await page.clock.fastForward(2800);
  await expect(controls).toHaveCSS('opacity', '1');
  await page.mouse.up();
  expect(await video.evaluate((v: HTMLVideoElement) => v.paused)).toBe(false);
  expect((await viewport.boundingBox())!.height).toBeCloseTo(frame.height, 0);
});

test('companion tabs preserve episode playback, chapter seeking and one scrolling reading panel', async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  const mock = await mockEpisodeVideo(page);
  const texts = ['前半段：保留來源與必要條件。'.repeat(50), '後半段：比較另一個觀念。'.repeat(30)];
  for (const episode of mock.fixture.view.episodes) {
    episode.script = {schema:'podcast-script/v2',provider:'synthetic',
      segments:texts.map((text, i) => ({...beat(i,episode.claims[i],'host',text), title:`章節 ${i + 1}`}))};
  }
  await page.goto(`/podcasts/${podcastId}`);
  const companion = page.locator('.podcast-companion');
  const episodes = page.getByRole('complementary', { name: '分集清單' });
  const transcriptTab = page.getByRole('tab', { name: '逐字稿', exact: true });
  const highlightsTab = page.getByRole('tab', { name: '本集重點', exact: true });
  const transcript = page.locator('#podcast-transcript-panel');
  const video = page.locator('video');
  await expect(page.getByRole('button', { name: '播放', exact: true })).toBeEnabled();
  await expect(transcript.getByRole('button').first()).toBeEnabled();
  await expect(companion.locator(':scope > .podcast-companion-stack')).toHaveCount(1);
  await expect(transcriptTab).toHaveAttribute('aria-selected', 'true');
  await expect(companion.getByRole('tabpanel')).toHaveCount(1);
  const tabBox = (await transcriptTab.boundingBox())!;
  await expect(page.getByRole('tab', { name: '章節', exact: true })).toBeVisible();
  await transcript.evaluate(el => { el.scrollTop = 300; });
  expect(await transcript.evaluate(el => el.scrollTop)).toBeGreaterThan(0);
  expect((await transcriptTab.boundingBox())!.y).toBeCloseTo(tabBox.y, 0);
  expect(await companion.evaluate(el => el.scrollTop)).toBe(0);
  await highlightsTab.click();
  await expect(page.getByRole('tabpanel', { name: '本集重點', exact: true })).toBeVisible();
  await expect(page.getByRole('tabpanel', { name: '逐字稿', exact: true })).toHaveCount(0);
  await expect(page.getByRole('navigation', { name: '本集章節' })).toHaveCount(0);
  const highlights = page.locator('#podcast-highlights-panel');
  await highlights.evaluate(el => { el.scrollTop = 300; });
  expect(await highlights.evaluate(el => el.scrollTop)).toBeGreaterThan(0);
  expect((await transcriptTab.boundingBox())!.y).toBeCloseTo(tabBox.y, 0);
  expect(await video.evaluate((v: HTMLVideoElement) => v.paused)).toBe(true);
  await highlightsTab.focus(); await page.keyboard.press('ArrowLeft');
  await expect(transcriptTab).toBeFocused();
  await expect(transcriptTab).toHaveAttribute('aria-selected', 'true');
  await page.keyboard.press('End'); await expect(highlightsTab).toBeFocused();
  await page.keyboard.press('Home'); await expect(page.getByRole('tab', {name:'章節',exact:true})).toBeFocused();
  await page.getByRole('tab', {name:'章節',exact:true}).click();
  await page.getByRole('navigation', { name: '本集章節' }).getByRole('button', { name: /後半說明/ }).click();
  await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.currentTime)).toBeCloseTo(6, 1);
  await transcriptTab.click();
  const activeCue = transcript.getByRole('button', { name: /後半段/ });
  await expect(activeCue).toHaveAttribute('aria-current', 'true');
  await page.getByRole('button', { name: '播放', exact: true }).click();
  await expect.poll(() => transcript.evaluate(el => el.scrollTop)).toBeGreaterThan(300);
  await highlightsTab.click();
  expect(await video.evaluate((v: HTMLVideoElement) => v.paused)).toBe(false);
  await transcriptTab.click();
  await expect(activeCue).toHaveAttribute('aria-current', 'true');
  await episodes.getByRole('button').nth(1).click();
  await expect(episodes.getByRole('button').nth(1)).toHaveAttribute('aria-current', 'true');
  await expect(video).toHaveAttribute('src', /episodes\/1\/video\/media$/);
  await transcriptTab.click();
  await expect(transcript.getByRole('button').first()).toBeEnabled();
  // 播放中切換集數不中斷：新的一集接著播放，逐字稿回到開頭附近跟著播放位置。
  await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.paused)).toBe(false);
  expect(await transcript.evaluate(el => el.scrollTop)).toBeLessThan(200);
  await page.setViewportSize({ width: 390, height: 844 });
  // 手機分頁移到播放器下方，逐字稿仍在單一內容區捲動。
  await expect.poll(() => transcript.evaluate(el => el.scrollHeight - el.clientHeight)).toBeGreaterThan(100);
  await expect(page.locator('.media-player')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await expect(companion.locator(':scope > .podcast-companion-stack')).toHaveCount(1);
  await highlightsTab.click();
  await expect(page.getByRole('tabpanel', { name: '本集重點', exact: true })).toBeVisible();
  // 重點同樣在固定高度內捲動。
  expect(await highlights.evaluate(el => getComputedStyle(el).overflowY)).toBe('auto');
});

test('watch page fills the left column with a 16:9 player, aligned title, companion column and overlay controls across screen sizes', async ({ page }, testInfo) => {
  await mockEpisodeVideo(page);
  for (const [width,height] of [[1536,730],[1440,900],[1300,900],[1200,900],[1024,768],[390,844]]) {
    await page.setViewportSize({width,height}); await page.goto(`/podcasts/${podcastId}`);
    await expect(page.getByRole('button',{name:'播放',exact:true})).toBeEnabled();
    const viewport=(await page.locator('.media-viewport').boundingBox())!;
    const companion=(await page.locator('.podcast-companion').boundingBox())!;
    const layout=(await page.locator('.podcast-watch-layout').boundingBox())!;
    const info=(await page.locator('.podcast-watch-info').boundingBox())!;
    expect(viewport.width / viewport.height).toBeCloseTo(16/9,2);
    expect(info.y).toBeGreaterThanOrEqual(viewport.y+viewport.height);
    // 影片與標題同一條左緣；教材名稱不在影片下方重複。
    expect(info.x).toBeCloseTo(viewport.x,0);
    await expect(page.locator('.podcast-watch-info')).not.toContainText('資料結構講義.pdf');
    if(width>720) {
      // 影片寬度＝左欄（受高度上限）；右欄吃掉剩餘寬度，兩者之間只有間距。
      expect(viewport.width).toBeCloseTo(Math.min(layout.width-20-Math.min(400,Math.max(340,width*.26)),(height-230)*16/9),0);
      expect(companion.x-(viewport.x+viewport.width)).toBeCloseTo(20,0);
      expect(companion.x).toBeGreaterThanOrEqual(viewport.x+viewport.width);
      expect(companion.width).toBeGreaterThanOrEqual(339);
      expect(companion.y).toBeCloseTo(viewport.y,0);
      // 右欄與播放器同高，標題在影片下方（可在第一屏之外）。
      const player=(await page.locator('.media-player').boundingBox())!;
      expect(companion.y+companion.height).toBeCloseTo(player.y+player.height,0);
      await expect(page.locator('.podcast-companion .podcast-episodes [aria-current="true"] .podcast-episode-number')).toHaveText('01');
    } else {
      expect(viewport.width).toBeCloseTo(layout.width,0);
      expect(companion.y).toBeGreaterThanOrEqual(info.y+info.height);
    }
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(width);
    await page.screenshot({path:testInfo.outputPath(`podcast-${width}.png`)});
  }
  for (const [width,height] of [[1536,730],[1440,900]]) {
    await page.setViewportSize({width,height});await page.goto(`/podcasts/${podcastId}`);
    await expect(page.getByRole('button',{name:'播放',exact:true})).toBeEnabled();
    await page.getByRole('button',{name:'劇院模式',exact:true}).click();
    await expect(page.getByRole('button',{name:'劇院模式',exact:true})).toHaveAttribute('aria-pressed','true');
    const theaterBox = (await page.locator('.media-viewport').boundingBox())!;
    const theaterLayout = (await page.locator('.podcast-watch-layout').boundingBox())!;
    const theaterInfo = (await page.locator('.podcast-watch-info').boundingBox())!;
    // 劇院模式影片橫跨整個內容寬，標題仍在第一屏。
    expect(theaterBox.width).toBeCloseTo(theaterLayout.width,0);
    expect(theaterInfo.y+theaterInfo.height).toBeLessThanOrEqual(height);
    await page.screenshot({path:testInfo.outputPath(`podcast-theater-${width}.png`)});
  }
  await page.getByRole('button',{name:'劇院模式',exact:true}).click();
  await page.locator('.media-viewport').focus();await page.keyboard.press('f');
  await expect.poll(()=>page.evaluate(()=>document.fullscreenElement?.className)).toContain('media-viewport');
  await page.keyboard.press('f');
  await expect.poll(()=>page.evaluate(()=>document.fullscreenElement)).toBeNull();
});

test('material podcast player keeps the chat entry in the material rail',async({page})=>{
 const {fixture}=await mockEpisodeVideo(page);
 for(const episode of fixture.view.episodes){episode.script=fixture.script;episode.audio={...fixture.view.episodes[0].audio!};}
 for(const width of [1920,1440,390]){
  await page.setViewportSize({width,height:900});await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
  await expect(page.locator('.podcast-watch-layout')).toBeVisible();
  // 問答入口在教材側欄（大桌機預設展開）；手機收在底部頁籤的「更多」裡。
  if(width<=720)await page.getByRole('navigation',{name:'教材導覽'}).getByRole('button',{name:'更多',exact:true}).click();
  const chat=page.getByRole('button',{name:'問小幫手',exact:true});await expect(chat).toBeVisible();const box=(await chat.boundingBox())!;
  const nav=(await page.getByRole('navigation',{name:'教材導覽'}).boundingBox())!;expect(box.x).toBeGreaterThanOrEqual(nav.x-0.5);expect(box.x+box.width).toBeLessThanOrEqual(nav.x+nav.width+0.5);
  if(width>720)expect((await page.locator('.rail').boundingBox())!.width).toBe(236);
 }
});


test('video subtitles follow media time, toggle and switch with the episode', async ({ page }) => {
  await mockEpisodeVideo(page);
  await page.goto(`/podcasts/${podcastId}`);
  const video=page.locator('video');
  await expect.poll(()=>video.evaluate((v:HTMLVideoElement)=>v.textTracks[0]?.cues?.length)).toBe(2);
  await expect(page.locator('.media-subtitles')).toContainText('前半段');
  await video.evaluate((v:HTMLVideoElement)=>{v.currentTime=7;});
  await expect.poll(()=>video.evaluate((v:HTMLVideoElement)=>(v.textTracks[0]?.activeCues?.[0] as VTTCue)?.text)).toBe('後半段');
  await page.getByRole('button',{name:'播放設定',exact:true}).click();
  const toggle=page.getByRole('switch',{name:'字幕',exact:true});
  await toggle.click();await expect(toggle).toHaveAttribute('aria-checked','false');
  await expect(page.locator('.media-subtitles')).toHaveCount(0);
  await toggle.click();await expect(toggle).toHaveAttribute('aria-checked','true');
  await expect(page.locator('.media-subtitles')).toContainText('後半段');
  await video.evaluate((v:HTMLVideoElement)=>{v.currentTime=1;});
  await expect.poll(()=>video.evaluate((v:HTMLVideoElement)=>(v.textTracks[0]?.activeCues?.[0] as VTTCue)?.text)).toBe('前半段');
  await page.getByRole('button',{name:'播放設定',exact:true}).click();
  await page.getByRole('button',{name:'下一集',exact:true}).click();
  await expect(video.locator('track')).toHaveAttribute('src',`/v1/podcasts/${podcastId}/episodes/1/subtitles`);
  await expect.poll(()=>video.evaluate((v:HTMLVideoElement)=>v.textTracks[0]?.cues?.length)).toBe(2);
});


test('long subtitles wrap inside mobile video and stay above visible controls', async ({ page }) => {
  await page.setViewportSize({width:390,height:844});
  await mockEpisodeVideo(page);
  const caption='這是較長的合成字幕，用來檢查手機換行與控制列是否遮住內容。'.repeat(3);
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/subtitles`,r=>r.fulfill({contentType:'text/vtt',body:`WEBVTT\n\n00:00:00.000 --> 00:00:12.000\n${caption}\n`}));
  await page.goto(`/podcasts/${podcastId}`);
  const text=page.locator('.media-subtitles');await expect(text).toHaveText(caption);
  const box=(await text.boundingBox())!,viewport=(await page.locator('.media-viewport').boundingBox())!,controls=(await page.locator('.media-playback-controls').boundingBox())!;
  expect(box.x).toBeGreaterThanOrEqual(viewport.x);
  const display=(await page.locator('.media-display').boundingBox())!;
  expect(box.y).toBeGreaterThanOrEqual(display.y);
  expect(box.x+box.width).toBeLessThanOrEqual(viewport.x+viewport.width);
  expect(box.y+box.height).toBeLessThanOrEqual(controls.y);
  expect(await text.evaluate(e=>e.scrollWidth<=e.clientWidth&&e.scrollHeight<=e.clientHeight)).toBe(true);
});


test('cancel and delete removes unfinished podcast instead of retaining a paused item',async({page})=>{
 const fixture=await mockPodcasts(page);await page.goto(`/podcasts/${podcastId}`);
 await page.getByRole('button',{name:'取消並刪除',exact:true}).click();
 await expect(page.getByRole('button',{name:'保留 Podcast',exact:true})).toBeFocused();
 await page.getByRole('button',{name:'保留 Podcast',exact:true}).click();expect(fixture.deletes()).toBe(0);
 await page.getByRole('button',{name:'取消並刪除',exact:true}).click();
 await page.getByRole('button',{name:'取消並刪除',exact:true}).click();
 await expect(page).toHaveURL(new RegExp(`/materials/${materialId}/podcasts$`));
 await expect(page.getByRole('heading',{name:'讓教材說給你聽'})).toBeVisible();
 expect(fixture.deletes()).toBe(1);expect(fixture.actions).toEqual([]);
 await page.reload();await expect(page.locator('.podcast-tile')).toHaveCount(0);
});

for(const entry of ['library','player']) test(`audio ready does not hide remaining generation or cancellation from ${entry}`,async({page})=>{
 const mock=await mockEpisodeVideo(page,'ready');
 mock.fixture.view.generation={active:true,completed_videos:1,failed_videos:0,expected_videos:3,steps:[{episode_index:0,step:'video',status:'completed',started_at:null,elapsed_seconds:45,queue_ahead:null},{episode_index:1,step:'video',status:'running',started_at:null,elapsed_seconds:45,queue_ahead:null}]};
 await page.goto(entry==='library'?'/podcasts':`/podcasts/${podcastId}`);
 if(entry==='player'){
  await expect(page.getByRole('heading',{name:'第 2 / 3 集'})).toBeVisible();
  await expect(page.locator('.status-timeline .is-active')).toHaveText('製作影片進行中');
 }
 else await expect(page.getByText(/影片.*生成中/)).toBeVisible();
 await expect(page.locator('video,audio')).toHaveCount(0);
 if(entry==='library')await expect(page.getByRole('button',{name:'開始收聽'})).toHaveCount(0);
 await page.getByRole('button',{name:'取消並刪除',exact:true}).click();
 await page.getByRole('button',{name:'取消並刪除',exact:true}).click();
 await expect(page.getByRole('heading',{name:'讓教材說給你聽'})).toBeVisible();
 expect(mock.fixture.deletes()).toBe(1);
});

// 雲端收聽進度：開啟時以伺服器位置為準，舊瀏覽器位置只在伺服器沒有紀錄時上傳一次。
async function mockProgress(page: Page, initial: { current: { episode_index: number; position_seconds: number } | null }) {
  const posts: Record<string, unknown>[] = [];
  let state = {
    schema: 'podcast-progress/v1', podcast_id: podcastId, credited_seconds: 0,
    current: initial.current && { ...initial.current, updated_at: '2026-10-21T00:00:00Z' },
    episodes: initial.current ? [{ episode_index: initial.current.episode_index, position_seconds: initial.current.position_seconds, completed: false }] : [],
  };
  await page.route(`**/v1/podcasts/${podcastId}/progress`, route => {
    if (route.request().method() === 'GET') return json(route, state);
    const body = route.request().postDataJSON();
    posts.push(body);
    const episode = { episode_index: body.episode_index, position_seconds: body.position_seconds, completed: !!body.ended };
    state = {
      ...state, credited_seconds: body.listened_seconds,
      current: { episode_index: body.episode_index, position_seconds: body.position_seconds, updated_at: '2026-10-21T00:00:01Z' },
      episodes: [...state.episodes.filter(e => e.episode_index !== body.episode_index), episode],
    };
    return json(route, state);
  });
  return posts;
}

test('cloud progress resumes the server episode and position over this browser', async ({ page }) => {
  await mockEpisodeVideo(page);
  const posts = await mockProgress(page, { current: { episode_index: 1, position_seconds: 4 } });
  await page.addInitScript(([key]) => localStorage.setItem(key, JSON.stringify({ episode: 0, time: 9 })), [`studydy.podcast.position:${sessionId}:${podcastId}`]);
  await page.goto(`/podcasts/${podcastId}`);
  await expect(page.getByRole('region', { name: '第 2 集播放器' })).toBeVisible();
  await expect(page.getByRole('button', { name: '播放', exact: true })).toBeEnabled();
  await expect.poll(() => page.locator('video').evaluate((v: HTMLVideoElement) => v.currentTime)).toBeCloseTo(4, 1);
  // 伺服器已有紀錄：不上傳此瀏覽器的位置。
  expect(posts).toEqual([]);
});

test('this browser position still resumes playback without being uploaded, and playback reports real listening time', async ({ page }) => {
  await mockEpisodeVideo(page);
  const posts = await mockProgress(page, { current: null });
  await page.addInitScript(([key]) => localStorage.setItem(key, JSON.stringify({ episode: 0, time: 3.5 })), [`studydy.podcast.position:${sessionId}:${podcastId}`]);
  await page.goto(`/podcasts/${podcastId}`);
  await expect(page.getByRole('button', { name: '播放', exact: true })).toBeEnabled();
  await expect.poll(() => page.locator('video').evaluate((v: HTMLVideoElement) => v.currentTime)).toBeCloseTo(3.5, 1);
  // 舊進度轉移已刪除：只在此瀏覽器接續，不上傳。
  expect(posts).toEqual([]);
  await page.getByRole('button', { name: '播放', exact: true }).click();
  await page.waitForTimeout(1600);
  await page.getByRole('button', { name: '暫停', exact: true }).click();
  await expect.poll(() => posts.length).toBeGreaterThan(0);
  const report = posts.at(-1)!;
  expect(report.episode_index).toBe(0);
  expect(report.listened_seconds).toBeGreaterThanOrEqual(1);
  expect(report.listened_seconds).toBeLessThanOrEqual(3);
  expect(Number(report.position_seconds)).toBeGreaterThan(3.5);
  // 切到下一集時送出原集位置；播放到結尾時標記聽完。
  await page.getByRole('slider', { name: '播放進度', exact: true }).fill('11.5');
  await page.getByRole('button', { name: '播放', exact: true }).click();
  await expect.poll(() => posts.some(p => p.ended === true && p.episode_index === 0), { timeout: 10_000 }).toBe(true);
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

test("ready Podcast exports each available format for the selected episode", async ({ page }) => {
  await mockEpisodeVideo(page);
  const requests: string[] = [];
  await page.route("**/episodes/*/export/*", route => {
    requests.push(new URL(route.request().url()).pathname);
    const format = route.request().url().split("/").pop();
    return route.fulfill({ status: 200, contentType: "application/octet-stream", headers: { "Content-Disposition": `attachment; filename*=UTF-8''episode.${format}` }, body: "saved export" });
  });
  await page.goto(`/podcasts/${podcastId}`);
  const controls = page.getByRole("menu", { name: "匯出本集" });
  for (const format of ["mp3", "md", "mp4"]) {
    await page.getByRole("button", { name: "匯出本集", exact: true }).click();
    const download = page.waitForEvent("download");
    await controls.getByRole("menuitem", { name: ({ mp3: "MP3 音檔", md: "逐字稿 Markdown", mp4: "MP4 影片" })[format], exact: true }).click();
    expect((await download).suggestedFilename()).toBe(`episode.${format}`);
  }
  expect(requests.every(path => path.includes("/episodes/0/export/"))).toBe(true);
});


test("transcript export appears after alignment without reloading the page", async ({ page }) => {
  const { fixture } = await mockEpisodeVideo(page, "failed");
  fixture.view.generation!.active = false;
  let aligned = false, reads = 0;
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/timeline`, route => {
    reads++;
    return aligned ? route.fallback() : json(route, { schema: "api-error/v1", request_id: sessionId,
      reason_code: "PODCAST_TIMELINE_NOT_READY", retryable: true, message: "Request could not be completed." }, 409);
  });
  await page.route("**/episodes/0/export/md", route => route.fulfill({ status: 200, contentType: "text/markdown",
    headers: { "Content-Disposition": "attachment; filename*=UTF-8''episode.md" }, body: "saved transcript" }));
  await page.goto(`/podcasts/${podcastId}`);
  const controls = page.getByRole("group", { name: "匯出本集" });
  await expect(controls.getByRole("button", { name: "匯出本集", exact: true })).toBeVisible();
  await expect.poll(() => reads).toBeGreaterThan(0);
  // 初次影片狀態讀取已結束，後續更新只能來自時間軸輪詢。
  await page.waitForTimeout(2500);
  aligned = true;
  await expect(controls.getByRole("button", { name: "匯出本集", exact: true })).toHaveAttribute("aria-haspopup", "menu");
  await controls.getByRole("button", { name: "匯出本集", exact: true }).click();
  const dialog = page.getByRole("menu", { name: "匯出本集" });
  const download = page.waitForEvent("download");
  await dialog.getByRole("menuitem", { name: "逐字稿 Markdown", exact: true }).click();
  expect((await download).suggestedFilename()).toBe("episode.md");
  await expect(dialog).toBeHidden();
  const settled = reads;
  await page.waitForTimeout(2500);
  expect(reads).toBe(settled);
});

for (const reason of ["PODCAST_TIMELINE_UNAVAILABLE", "PODCAST_TIMELINE_SOURCE_MISMATCH"]) {
  test(`transcript export stops polling on ${reason}`, async ({ page }) => {
    const { fixture } = await mockEpisodeVideo(page, "failed");
    fixture.view.generation!.active = false;
    let reads = 0;
    let releaseVideo!: () => void;
    const videoGate = new Promise<void>(resolve => { releaseVideo = resolve; });
    await page.route(`**/v1/podcasts/${podcastId}/episodes/*/video`, async route => {
      await videoGate;
      await route.fallback();
    });
    const firstTimeline = page.waitForResponse(response => response.url().endsWith('/episodes/0/timeline'));
    await page.route(`**/v1/podcasts/${podcastId}/episodes/*/timeline`, route => {
      reads++;
      return json(route, { schema: "api-error/v1", request_id: sessionId, reason_code: reason,
        retryable: false, message: "Request could not be completed." }, 409);
    });
    await page.goto(`/podcasts/${podcastId}`);
    const controls = page.getByRole("group", { name: "匯出本集" });
    await expect(controls.getByRole("button", { name: "匯出本集", exact: true })).toBeVisible();
    await (await firstTimeline).finished();
    // 先完成版本 0 的初讀，再讓影片版本 1 到達；這次正常重讀不算錯誤輪詢。
    releaseVideo();
    await expect.poll(() => reads).toBe(2);
    const settled = reads;
    await page.waitForTimeout(2500);
    expect(reads).toBe(settled);
    await expect(controls.getByRole("button", { name: "匯出本集", exact: true })).toBeVisible();
  });
}


test('podcast generation follows the upload processing layout with overall progress and current episode steps',async({page},testInfo)=>{
 const {view}=await mockPodcasts(page);
 view.episodes=[view.episodes[1]];view.episode_count=1;view.completed_episodes=0;view.video_enabled=false;
 const steps:NonNullable<PodcastView['generation']>['steps']=[
  {episode_index:0,step:'script',status:'completed',started_at:'2026-10-27T00:00:00Z',elapsed_seconds:53,queue_ahead:null},
  {episode_index:0,step:'audio',status:'queued',started_at:'2026-10-27T00:00:53Z',elapsed_seconds:65,queue_ahead:null},
  {episode_index:0,step:'alignment',status:'waiting',started_at:null,elapsed_seconds:null,queue_ahead:null},
 ];
 view.episodes[0].script={schema:'podcast-script/v2',provider:'synthetic',segments:view.episodes[0].claims.map((c,i)=>beat(i,c,'host','已核對的合成內容。'))};
 view.generation={active:true,completed_videos:0,failed_videos:0,expected_videos:0,steps};
 await page.goto(`/podcasts/${podcastId}`);
 await expect(page.getByRole('heading',{name:'第 1 / 1 集',exact:true})).toBeVisible();
 await expect(page.getByRole('progressbar',{name:'整體進度 33%'})).toHaveAttribute('aria-valuenow','33');
 await expect(page.locator('.progress-estimate-note')).toContainText('已完成 0 / 1 集');
 await expect(page.locator('.processing-timeline li').nth(1)).toContainText('排隊中');
 await expect(page.locator('.processing-timeline li').nth(2)).toContainText('尚未開始');
 await expect(page.locator('.processing-timeline li.is-complete')).toHaveText(/寫講稿/);
 for(const [width,height] of [[1440,900],[1300,900],[1200,900],[1024,768],[390,844]]){
  await page.setViewportSize({width,height});await page.screenshot({path:testInfo.outputPath(`podcast-steps-${width}.png`),animations:'disabled'});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 }
 steps[1].status='running';await expect(page.locator('.processing-times')).toContainText('最近更新');
 view.status='failed';view.error_code='PODCAST_SCRIPT_NEEDS_REVIEW';steps[1].status='failed';
 await expect(page.getByRole('alert')).toHaveText('本集大部分重點無法核對原文，因此尚未發布音訊。可接續生成重試。');
 await expect(page.getByRole('button',{name:'接續生成'})).toBeVisible();
});

test('published partial podcast explains omitted content in transcript and highlights',async({page},testInfo)=>{
 const {fixture}=await mockEpisodeVideo(page);
 fixture.view.episodes[0].omitted_content=[{segment_index:2,claim_ids:[fixture.view.episodes[0].claims[0].claim_id],reason:'source_check_failed'}];
 await page.goto(`/podcasts/${podcastId}`);
 const note='有一段因無法核對原文而略過。';
 await expect(page.getByRole('tabpanel',{name:'逐字稿',exact:true}).getByText(note,{exact:true})).toBeVisible();
 await expect(page.getByRole('tabpanel',{name:'逐字稿',exact:true}).getByRole('button',{name:/前半段/})).toBeVisible();
 await page.getByRole('tab',{name:'本集重點',exact:true}).click();
 await expect(page.getByRole('tabpanel',{name:'本集重點',exact:true}).getByText(note,{exact:true})).toBeVisible();
 await page.screenshot({path:testInfo.outputPath('podcast-omission.png'),animations:'disabled'});
});


for (const mode of ['ready', 'removed'] as const) test(`mobile ${mode} player settings fit inside the player and remain operable`, async ({ page }, testInfo) => {
  await page.setViewportSize({width:390,height:844});await mockEpisodeVideo(page);
  if(mode==='removed') await page.route(`**/v1/podcasts/${podcastId}/episodes/*/video`,route=>json(route,{schema:'podcast-video/v1',podcast_id:podcastId,episode_index:Number(new URL(route.request().url()).pathname.split('/').at(-2)),status:'removed',version:2,error_code:null,video:null}));
  await page.goto(`/podcasts/${podcastId}`);
  await expect(page.getByRole('button',{name:'播放',exact:true})).toBeEnabled();
  await page.getByRole('button',{name:'播放設定',exact:true}).click();
  const menu=page.getByRole('group',{name:'播放設定選單'});
  const player=(await page.locator('.media-player').boundingBox())!,box=(await menu.boundingBox())!;
  expect(box.y).toBeGreaterThanOrEqual(player.y);
  expect(box.y+box.height).toBeLessThanOrEqual(player.y+player.height);
  await menu.getByLabel('設定音量',{exact:true}).fill('0.4');
  expect(await page.locator('video').evaluate((v:HTMLVideoElement)=>v.volume)).toBeCloseTo(.4);
  await menu.getByRole('slider',{name:'播放速度',exact:true}).fill('0.5');
  expect(await page.locator('video').evaluate((v:HTMLVideoElement)=>v.playbackRate)).toBe(.5);
  await page.getByRole('button',{name:'播放設定',exact:true}).click();
  await page.screenshot({path:testInfo.outputPath(`settings-${mode}-390.png`)});
});

for (const [width, height] of [[1440, 900], [1920, 1080], [1024, 768]]) test(`video fits the viewport in both modes (title in first screen only in theater) at ${width}`, async ({page}) => {
  await mockEpisodeVideo(page);
  await page.setViewportSize({width, height});
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
  await expect(page.getByRole('button', {name:'播放', exact:true})).toBeEnabled();
  for (const theater of [false, true]) {
    if (theater) await page.getByRole('button', {name:'劇院模式', exact:true}).click();
    const screen = (await page.locator('.media-viewport').boundingBox())!;
    const info = (await page.locator('.podcast-watch-info').boundingBox())!;
    expect(screen.y).toBeGreaterThanOrEqual(0);
    // 一般模式影片高度不超過視窗、標題可在捲動後；劇院模式標題仍在第一屏。
    if (theater) expect(info.y + info.height).toBeLessThanOrEqual(height);
    else expect(screen.y + screen.height).toBeLessThanOrEqual(height);
    // 劇院模式比照 YouTube：橫跨內容寬、高度受限，比例可寬於 16:9。
    if (theater) expect(screen.width / screen.height).toBeGreaterThanOrEqual(16/9 - .01);
    else expect(screen.width / screen.height).toBeCloseTo(16/9, 2);
    expect(await page.evaluate(() => window.scrollY)).toBe(0);
    expect(await page.locator('video').evaluate(element => getComputedStyle(element).objectFit)).toBe('contain');
  }
});
