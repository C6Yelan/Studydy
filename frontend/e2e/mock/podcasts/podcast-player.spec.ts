/**
 * 驗證 Podcast 的影音播放與逐字稿操作。
 *
 * 涵蓋情境：桌機與手機控制、字幕與跳轉、切集與續播、媒體就緒狀態及檔案匯出。
 * 測試環境：以 podcast-mocks.ts 與 silent-wav 提供模擬節目和媒體，並用 material-rail 測試輔助檔檢查教材側欄入口。
 */

import { expectChatInMaterialRail } from "../../fixtures/material-rail";
import { expect, test, type Page } from "@playwright/test";
import { materialId, sessionId, json } from "../../fixtures/knowledge-map";
import { silentWav } from '../../fixtures/silent-wav';
import { podcastId, beat, mockEpisodeVideo } from "./podcast-mocks";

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
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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
 const wav = silentWav(1);
 await page.route(`**/v1/podcasts/${podcastId}/episodes/*/audio`,r=>r.fulfill({status:200,contentType:'audio/wav',body:wav}));
 await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);await page.getByRole('button',{name:'播放',exact:true}).waitFor();
 await page.locator('video').evaluate((a:HTMLAudioElement)=>{a.play=()=>Promise.reject(new DOMException('intentional pause','AbortError'));});
 await page.getByRole('button',{name:'播放',exact:true}).click();await page.waitForTimeout(150);
 await expect(page.getByText('暫時無法播放，請按播放重試。')).toHaveCount(0);
 await page.locator('video').evaluate((a:HTMLAudioElement)=>{a.play=()=>Promise.reject(new DOMException('blocked playback','NotAllowedError'));});
 await page.getByRole('button',{name:'播放',exact:true}).click();await expect(page.getByText('暫時無法播放，請按播放重試。')).toBeVisible();
});

test('timeline still aligning after audio completes keeps waiting, then shows timed transcript',async({page})=>{
  await mockEpisodeVideo(page);
  let aligned=false;
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/timeline`,r=>aligned
    ?r.fallback()
    :json(r,{schema:'api-error/v1',request_id:sessionId,reason_code:'PODCAST_TIMELINE_NOT_READY',retryable:true,message:'Request could not be completed.'},409));
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
  const transcript=page.getByRole('tabpanel',{name:'逐字稿',exact:true});
  await expect(transcript).toContainText('時間軸尚未準備完成');
  await expect(transcript.getByRole('alert')).toHaveCount(0);
  aligned=true;
  await expect(transcript.getByRole('button',{name:/前半段/})).toBeVisible();
  await expect(transcript.getByRole('alert')).toHaveCount(0);
});

test('formal video player shares controls, transcript seek, pages and logout boundary',async({page})=>{
  await mockEpisodeVideo(page);
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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
  const mock=await mockEpisodeVideo(page,'pending');await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
  await expect(page.getByRole('tabpanel',{name:'逐字稿',exact:true})).toContainText('第二個來源比較');
  for(const name of ['問目前播放這一段','問這一段','查看這段來源','同步圖卡','檢測 Podcast 涵蓋的概念']) await expect(page.getByText(name,{exact:true})).toHaveCount(0);
  await expect(page.locator('video track')).toHaveCount(1);
  await expect(page.getByRole('tab',{name:'章節',exact:true})).toBeVisible();
  await expect(page.getByRole('tab',{name:'逐字稿',exact:true})).toHaveAttribute('aria-selected','true');
  await expect(page.getByRole('tabpanel',{name:'本集重點',exact:true})).toHaveCount(0);
});

test('video surface toggles once and controls recover from idle with keyboard and pointer',async({page})=>{
  await mockEpisodeVideo(page);await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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
  await mockEpisodeVideo(page);await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
  await expect(page.getByRole('button', { name: '播放', exact: true })).toBeEnabled();
  for (const [width, height] of [[1366, 768], [390, 844]]) {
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
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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
  for (const [width,height] of [[1536,730],[390,844]]) {
    await page.setViewportSize({width,height}); await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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
  const screen = page.locator('.media-viewport.has-video');
  const theater = page.getByRole('button',{name:'劇院模式',exact:true});
  for (const [width,height] of [[1536,730]]) {
    await page.setViewportSize({width,height});await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
    await expect(page.getByRole('button',{name:'播放',exact:true})).toBeEnabled();
    await screen.hover();
    await theater.click();
    await expect(theater).toHaveAttribute('aria-pressed','true');
    const theaterBox = (await page.locator('.media-viewport').boundingBox())!;
    const theaterLayout = (await page.locator('.podcast-watch-layout').boundingBox())!;
    const theaterInfo = (await page.locator('.podcast-watch-info').boundingBox())!;
    // 劇院模式影片橫跨整個內容寬，標題仍在第一屏。
    expect(theaterBox.width).toBeCloseTo(theaterLayout.width,0);
    expect(theaterInfo.y+theaterInfo.height).toBeLessThanOrEqual(height);
    await page.screenshot({path:testInfo.outputPath(`podcast-theater-${width}.png`)});
  }
  // 切換版面後滑鼠可能落在播放器外，移回影片才會重新顯示控制列。
  await screen.hover();
  await theater.click();
  await expect(theater).toHaveAttribute('aria-pressed','false');
  await screen.focus();await page.keyboard.press('f');
  await expect.poll(()=>page.evaluate(()=>document.fullscreenElement?.className)).toContain('media-viewport');
  await page.keyboard.press('f');
  await expect.poll(()=>page.evaluate(()=>document.fullscreenElement)).toBeNull();
});

test('material podcast player keeps the chat entry in the material rail',async({page})=>{
 const {fixture}=await mockEpisodeVideo(page);
 for(const episode of fixture.view.episodes){episode.script=fixture.script;episode.audio={...fixture.view.episodes[0].audio!};}
 for(const width of [1440,390]){
  await page.setViewportSize({width,height:900});await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
  await expect(page.locator('.podcast-watch-layout')).toBeVisible();
  await expectChatInMaterialRail(page, width);
 }
});

test('video subtitles follow media time, toggle and switch with the episode', async ({ page }) => {
  await mockEpisodeVideo(page);
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
  const text=page.locator('.media-subtitles');await expect(text).toHaveText(caption);
  const box=(await text.boundingBox())!,viewport=(await page.locator('.media-viewport').boundingBox())!,controls=(await page.locator('.media-playback-controls').boundingBox())!;
  expect(box.x).toBeGreaterThanOrEqual(viewport.x);
  const display=(await page.locator('.media-display').boundingBox())!;
  expect(box.y).toBeGreaterThanOrEqual(display.y);
  expect(box.x+box.width).toBeLessThanOrEqual(viewport.x+viewport.width);
  expect(box.y+box.height).toBeLessThanOrEqual(controls.y);
  expect(await text.evaluate(e=>e.scrollWidth<=e.clientWidth&&e.scrollHeight<=e.clientHeight)).toBe(true);
});

// 雲端收聽進度優先。伺服器無紀錄時從此瀏覽器的位置接續，開始播放後才回報。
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
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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

test("ready Podcast exports each available format for the selected episode", async ({ page }) => {
  await mockEpisodeVideo(page);
  const requests: string[] = [];
  await page.route("**/episodes/*/export/*", route => {
    requests.push(new URL(route.request().url()).pathname);
    const format = route.request().url().split("/").pop();
    return route.fulfill({ status: 200, contentType: "application/octet-stream", headers: { "Content-Disposition": `attachment; filename*=UTF-8''episode.${format}` }, body: "saved export" });
  });
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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

for (const [reason,message] of [
  ['PODCAST_TIMELINE_UNAVAILABLE','這一集的時間軸無法使用。'],
  ['PODCAST_TIMELINE_SOURCE_MISMATCH','時間軸與本集原稿、音訊或來源不一致。'],
] as const) {
  test(`transcript export stops polling on ${reason}`, async ({ page }) => {
    const { fixture, ready } = await mockEpisodeVideo(page, "failed");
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
    await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
    const controls = page.getByRole("group", { name: "匯出本集" });
    const exportButton = controls.getByRole("button", { name: "匯出本集", exact: true });
    await expect(exportButton).toBeVisible();
    await (await firstTimeline).finished();
    // 先完成版本 0 的初讀，再讓影片版本 1 到達；這次正常重讀不算錯誤輪詢。
    releaseVideo();
    await expect.poll(() => reads).toBe(2);
    const settled = reads;
    await page.waitForTimeout(2500);
    expect(reads).toBe(settled);
    await expect(exportButton).toBeVisible();
    await expect(exportButton).not.toHaveAttribute("aria-haspopup", "menu");

    ready();
    await page.reload();
    await expect(page.locator("video")).toHaveAttribute("src", /\/episodes\/0\/video\/media$/);
    const transcript = page.getByRole("tabpanel", { name: "逐字稿", exact: true });
    await expect(transcript.getByRole("alert")).toHaveText(message);
    const readyReads = reads;
    await page.waitForTimeout(2500);
    expect(reads).toBe(readyReads);
  });
}

test('published partial podcast explains omitted content in transcript and highlights',async({page},testInfo)=>{
 const {fixture}=await mockEpisodeVideo(page);
 fixture.view.episodes[0].omitted_content=[{segment_index:2,claim_ids:[fixture.view.episodes[0].claims[0].claim_id],reason:'source_check_failed'}];
 await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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
  await page.goto(`/materials/${materialId}/podcasts/${podcastId}`);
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

for (const [width, height] of [[1440, 900]]) test(`video fits the viewport in both modes (title in first screen only in theater) at ${width}`, async ({page}) => {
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
