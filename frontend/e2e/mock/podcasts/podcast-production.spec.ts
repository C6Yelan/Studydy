/**
 * 驗證 Podcast 製作進度與未完成節目的處理。
 *
 * 涵蓋情境：部分成果、恢復及重試、取消製作、單集影片刪除，以及整體與單集進度。
 * 測試環境：使用 podcast-mocks.ts 模擬製作狀態、劇本及單集影片回應。
 */

import { expect, test } from "@playwright/test";
import type { PodcastView } from "../../../src/api/contracts";
import { artifactId, materialId, json } from "../../fixtures/knowledge-map";
import { podcastId, beat, mockPodcasts, mockEpisodeVideo } from "./podcast-mocks";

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

test('unfinished Podcasts show only saved progress, cancel and retry',async({page})=>{
 const fixture=await mockPodcasts(page);
 fixture.view.generation={active:true,completed_videos:0,failed_videos:0,expected_videos:3,steps:[{episode_index:0,step:'script',status:'completed',started_at:null,elapsed_seconds:12,queue_ahead:null},{episode_index:1,step:'script',status:'running',started_at:null,elapsed_seconds:12,queue_ahead:null}]};
 await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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

test('deleting one episode video keeps its audio, transcript and other episodes',async({page})=>{
  await mockEpisodeVideo(page);
  const removed=new Set<number>();const deletes:string[]=[];
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/video`,r=>{
    const index=Number(new URL(r.request().url()).pathname.split('/').at(-2));
    if(r.request().method()==='DELETE'){deletes.push(`${index}:${r.request().headers().origin??''}`);removed.add(index);}
    if(!removed.has(index))return r.fallback();
    return json(r,{schema:'podcast-video/v1',podcast_id:podcastId,episode_index:index,status:'removed',version:3,error_code:null,video:null});
  });
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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
  const mock=await mockEpisodeVideo(page,'failed');await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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

test('cancel and delete removes unfinished podcast instead of retaining a paused item',async({page})=>{
 const fixture=await mockPodcasts(page);await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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
 await page.goto(entry==='library'?'/podcasts':`/materials/${materialId}/podcasts/${podcastId}`);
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
 await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
 await expect(page.getByRole('heading',{name:'第 1 / 1 集',exact:true})).toBeVisible();
 await expect(page.getByRole('progressbar',{name:'整體進度 33%'})).toHaveAttribute('aria-valuenow','33');
 await expect(page.locator('.progress-estimate-note')).toContainText('已完成 0 / 1 集');
 await expect(page.locator('.processing-timeline li').nth(1)).toContainText('排隊中');
 await expect(page.locator('.processing-timeline li').nth(2)).toContainText('尚未開始');
 await expect(page.locator('.processing-timeline li.is-complete')).toHaveText(/寫講稿/);
 for(const [width,height] of [[1440,900],[390,844]]){
  await page.setViewportSize({width,height});await page.screenshot({path:testInfo.outputPath(`podcast-steps-${width}.png`),animations:'disabled'});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 }
 steps[1].status='running';await expect(page.locator('.processing-times')).toContainText('最近更新');
 view.status='failed';view.error_code='PODCAST_SCRIPT_NEEDS_REVIEW';steps[1].status='failed';
 await expect(page.getByRole('alert')).toHaveText('本集大部分重點無法核對原文，因此尚未發布音訊。可接續生成重試。');
 await expect(page.getByRole('button',{name:'接續生成'})).toBeVisible();
});
