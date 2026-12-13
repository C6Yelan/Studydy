/**
 * 驗證已儲存 Podcast 的播放介面與逐字內容。
 *
 * 涵蓋情境：保留原始逐字稿與內部字幕，檢查音訊分段讀取，並確認介面已移除舊測驗和字幕入口。
 * 測試環境：使用隔離的真 API 和測試資料。
 */

import {expect,test} from '@playwright/test';
import { loginToApi } from "../../fixtures/api-login";
test.skip(process.env.STUDYDY_E2E_PODCAST_INTERACTION!=='true','Requires isolated Podcast API/DB fixture');
const data=JSON.parse(process.env.STUDYDY_E2E_PODCAST_DATA??'{}');

test('real API keeps the original transcript and internal captions without retired UI',async({page})=>{
  const errors:string[]=[];page.on('pageerror',e=>errors.push(e.message));
  await loginToApi(page);
  await page.goto(`/materials/${data.material}/podcasts/${data.podcast}`);
  await expect(page.getByRole('tabpanel',{name:'逐字稿',exact:true})).toContainText('堆疊');
  await expect(page.locator('video')).toHaveAttribute('src',new RegExp(`/v1/podcasts/${data.podcast}/episodes/0/audio$`));
  await expect.poll(()=>page.locator('video').evaluate((v:HTMLVideoElement)=>v.readyState)).toBeGreaterThan(0);
  const audio=await page.request.get(`/v1/podcasts/${data.podcast}/episodes/0/audio`,{headers:{Range:'bytes=0-3'}});
  expect(audio.status()).toBe(206);expect(audio.headers()['content-type']).toBe('audio/flac');
  const timeline=await (await page.request.get(`/v1/podcasts/${data.podcast}/episodes/0/timeline`)).json();
  expect(timeline.source_resolver).toContain(encodeURIComponent(data.revision).replaceAll('%3A',':'));
  const vtt=await (await page.request.get(`/v1/podcasts/${data.podcast}/episodes/0/subtitles`)).text();
  expect(vtt).toContain('WEBVTT');expect(vtt).toContain('-->');
  expect(vtt.match(/ --> /g)?.length).toBeGreaterThan(timeline.segments.length);
  expect(timeline.segments).toHaveLength(1);
  await expect(page.getByRole('button',{name:'進入既有測驗',exact:true})).toHaveCount(0);
  await expect(page.getByText('字幕',{exact:true})).toHaveCount(0);
  expect(errors).toEqual([]);
});
