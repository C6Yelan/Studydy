/**
 * 驗證教材工作區的側欄、搜尋與已發布來源清單。
 *
 * 涵蓋情境：桌機與手機導覽、來源篩選、上傳錯誤，以及切換頁籤時的讀取提示與資料更新。
 * 測試環境：以 knowledge-map 測試輔助檔模擬教材 API，並使用 material-tools-mocks.ts 的教材地圖路徑。
 */

import { expect, test } from '@playwright/test';
import {artifactId,materialId,runId,structureRevision,structureView,mockKnowledgeMapApi,json} from '../../fixtures/knowledge-map';
import { mapPath } from "./material-tools-mocks";

test('material rail sits beside the content; map search floats on the map and only content pages with their own lists keep a search field',async({page})=>{
 await mockKnowledgeMapApi(page,structureView());
 await page.route('**/v1/card-sets',r=>json(r,{schema:'card-set-list/v1',card_sets:[]}));
 await page.route('**/v1/podcasts',r=>json(r,{schema:'podcast-list/v1',podcasts:[]}));
 await page.route('**/v1/materials/*/research',r=>json(r,{researches:[]}));
 await page.route(`**/v1/materials/${materialId}/sources`,r=>json(r,{schema:'material-sources/v1',material_id:materialId,sources:[],discard_requested:false}));
 for(const width of [1440,390]){
  await page.setViewportSize({width,height:844});await page.goto(mapPath);
  const navigation=page.getByRole('navigation', { name: '教材導覽' });
  const nav=(await navigation.boundingBox())!;
  // 教材內只有教材側欄；全站側欄與搜尋隱藏。
  await expect(page.getByRole('navigation', { name: '主要導覽' })).toHaveCount(0);
  // 內容的上緣：桌機是視窗頂端，手機是教材頂端列下方。
  const top=async()=>{const rail=(await page.locator('.material-rail').boundingBox())!;return width>720?0:rail.y+rail.height;};
  // 地圖搜尋浮在地圖上；手機先顯示搜尋圖示，不另佔一列。
  const searchAnchor=width===390?page.getByRole('button',{name:'開啟概念搜尋'}):page.getByRole('searchbox',{name:'搜尋概念或關鍵字'});
  await expect(searchAnchor).toBeVisible();
  const anchor=(await searchAnchor.boundingBox())!;const graph=(await page.locator('.focus-graph').boundingBox())!;
  expect(anchor.y).toBeGreaterThanOrEqual(graph.y);expect(anchor.x).toBeGreaterThanOrEqual(graph.x);expect(anchor.y+anchor.height).toBeLessThanOrEqual(graph.y+graph.height);
  expect(graph.y-await top()).toBeLessThanOrEqual(32);
  for(const [item,label] of [['學習進度',null],['翻卡片',null],['聽 Podcast',null],['找更多資料','想多了解什麼？'],['原始檔案','搜尋原始檔案']] as const){
   if(width<=720&&(item==='找更多資料'||item==='原始檔案'))await navigation.getByRole('button',{name:'更多',exact:true}).click();
   await navigation.getByRole('link',{name:item,exact:true}).click();
   await expect(navigation.getByRole('link',{name:item,exact:true,includeHidden:true})).toHaveAttribute('aria-current','page');
   // 側欄不隨換頁移動（收合與展開只差左右留白）。
   const currentNav=(await navigation.boundingBox())!;expect(Math.abs(currentNav.y-nav.y)).toBeLessThanOrEqual(1);expect((await page.locator('.material-rail').boundingBox())!.x).toBe(0);
   if(label){
    await page.getByLabel(label,{exact:true}).waitFor();const box=(await page.getByLabel(label,{exact:true}).boundingBox())!;
    if(width>720)expect(box.x).toBeGreaterThanOrEqual(currentNav.x+currentNav.width);else expect(box.y).toBeGreaterThanOrEqual(await top());
   } else await expect(page.getByLabel('搜尋概念或關鍵字',{exact:true})).toHaveCount(0);
   // 問小幫手在教材側欄裡（手機收在「更多」）。
   if(width>720){const voice=(await navigation.getByRole('button',{name:'問小幫手',exact:true}).boundingBox())!;expect(voice.x).toBeGreaterThanOrEqual(currentNav.x);expect(voice.x+voice.width).toBeLessThanOrEqual(currentNav.x+currentNav.width);}
   if(item==='翻卡片'||item==='聽 Podcast'){
    await expect(page.locator('.material-search-row').getByRole('searchbox')).toHaveCount(0);
    const create=(await page.locator('.material-search-row').getByRole('button',{name:item==='翻卡片'?'建立卡組':'建立 Podcast',exact:true}).boundingBox())!;
    if(width>720)expect(create.x).toBeGreaterThanOrEqual(currentNav.x+currentNav.width);else{expect(create.y).toBeGreaterThanOrEqual(await top());expect(create.y+create.height).toBeLessThanOrEqual(currentNav.y);}
   }
  }
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 }
});

test('published sources filter files without idle update steps and keep upload errors visible',async({page})=>{
 await mockKnowledgeMapApi(page,structureView());
 const names=['甲教材.pdf','乙教材.pdf'];
 await page.route(`**/v1/materials/${materialId}/sources`,r=>json(r,{schema:'material-sources/v1',material_id:materialId,discard_requested:false,sources:names.map((name,i)=>({source_id:`${i+1}1111111-1111-4111-8111-111111111111`,normalization_id:`${i+1}2222222-2222-4222-8222-222222222222`,original_artifact_id:artifactId,display_name: name, analysis_mode: "full", analysis_page_count: 2, source_kind: "document", duration_seconds: null, image_count: null, transcript_source: null, transcript_display_name: null, original_name:name,origin:i?'research':'upload',media_type:'application/pdf',status:'ready',attempt:1,page_count:2,included:true,error_code:null,normalized_artifact_id:artifactId}))}));
 await page.goto(`/materials/${materialId}/sources`);await expect(page.locator('.material-rail-name')).toHaveText('目前教材Data structures.pdf');await expect(page.locator('.source-guide')).toHaveCount(0);await expect(page.locator('.source-list-footer')).toHaveCount(0);
 await expect(page.getByRole('region',{name:'使用者上傳',exact:true})).toContainText('甲教材.pdf');
 await expect(page.getByRole('region',{name:'找更多資料加入的來源',exact:true})).toContainText('乙教材.pdf');
 await expect(page.getByRole('button',{name:'開啟目前地圖',exact:true})).toHaveCount(0);
 await page.getByLabel('搜尋原始檔案',{exact:true}).fill('乙');await expect(page.locator('.source-row')).toHaveCount(1);await expect(page.locator('.source-row .source-number')).toHaveText('2');
 await page.getByRole('button',{name:'新增來源',exact:true}).click();
 await expect(page.locator('.learning-step-label').last()).toHaveText('更新知識地圖');
 await page.getByLabel('選擇新增教材',{exact:true}).setInputFiles({name:'unsupported.exe',mimeType:'application/octet-stream',buffer:Buffer.from('fixture')});await expect(page.locator('#source-selection-error')).toBeVisible();await page.getByRole('button',{name:'返回原始檔案',exact:true}).click();await expect(page.locator('.source-row')).toHaveCount(2);
});

test('fast reads do not flash a loading message; slow reads and failures remain visible',async({page})=>{
 await mockKnowledgeMapApi(page,structureView());
 // install 後時鐘仍會走，進頁前先暫停，避免導覽耗時算進提示的 350ms 延遲。
 const now = Date.now();
 await page.clock.install({time:new Date(now - 60_000)});
 await page.clock.pauseAt(new Date(now));
 await page.route('**/v1/card-sets',r=>json(r,{schema:'card-set-list/v1',card_sets:[]}));
 const material={schema:'material-library-item/v1',material_id:materialId,source_artifact_id:artifactId,display_name:'測試教材',size_bytes:100,created_at:'2026-10-04T00:00:00Z',head_revision:structureRevision,latest_attempt:null,study_sessions:[],available_structures:[{run_id:runId,knowledge_structure_revision:structureRevision,created_at:'2026-10-04T00:00:00Z',status:'succeeded'}]};
 let release!:()=>void;let held=new Promise<void>(resolve=>release=resolve);let fail=false;
 await page.route(`**/v1/materials/${materialId}`,async r=>{await held;return fail?json(r,{schema:'api-error/v1',request_id:materialId,reason_code:'RESOURCE_NOT_FOUND',retryable:false,message:'Unavailable'},404):json(r,material);});
 const firstRead = page.waitForRequest(request => new URL(request.url()).pathname === `/v1/materials/${materialId}`);
 await page.goto(`/materials/${materialId}/concept-cards`);await firstRead;await page.clock.runFor(100);await expect(page.getByText('正在讀取教材',{exact:true})).toHaveCount(0);release();
 await expect(page.getByRole('link', { name: '翻卡片',exact:true})).toBeVisible();
 await expect(page.getByRole('region',{name:'教材概念卡',exact:true})).toBeVisible();
 await page.clock.runFor(500);await expect(page.getByText('正在讀取教材',{exact:true})).toHaveCount(0);
 held=new Promise<void>(resolve=>release=resolve);fail=true;
 const secondRead = page.waitForRequest(request => new URL(request.url()).pathname === `/v1/materials/${materialId}`);
 await page.reload();await secondRead;await page.clock.runFor(400);await expect(page.getByText('正在讀取教材',{exact:true})).toBeVisible();await expect(page.locator('.quiet-loading .loading-ring')).toHaveCount(0);release();await expect(page.getByRole('heading',{name:'無法讀取教材',exact:true})).toBeVisible();
});

test('switching tabs reuses the material index while still fetching a fresh copy',async({page})=>{
 await mockKnowledgeMapApi(page,structureView());await page.route('**/v1/card-sets',r=>json(r,{schema:'card-set-list/v1',card_sets:[]}));
 await page.goto(mapPath);await expect(page.locator('.react-flow')).toBeVisible();let reads=0;let release!:()=>void;const held=new Promise<void>(resolve=>release=resolve);
 await page.route(`**/v1/materials/${materialId}`,async r=>{reads++;await held;return r.fulfill({status:500,json:{schema:'api-error/v1',request_id:materialId,reason_code:'INTERNAL_ERROR',retryable:true,message:'Temporary failure'}});});
 await page.getByRole('link', { name: '翻卡片',exact:true}).click();await expect(page.getByRole('link', { name: '翻卡片',exact:true})).toHaveAttribute('aria-current', 'page');await expect.poll(()=>reads).toBe(1);release();await expect(page.getByRole('heading',{name:'無法讀取教材',exact:true})).toBeVisible();
});
