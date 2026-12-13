/**
 * 驗證教材工作區的學習小幫手與來源工具。
 *
 * 涵蓋情境：文字和語音對話、麥克風權限及音訊釋放、補充來源搜尋與發布、教材工具導覽。
 * 測試環境：以 mock API 回應驅動前端。
 */

import { expect, test } from '@playwright/test';
import { artifactId, materialId, structureRevision, structureView, mockKnowledgeMapApi, json } from '../../fixtures/knowledge-map';
import type { VoiceTurn } from '../../../src/features/material-tools/voice/types';
import { silentWav } from '../../fixtures/silent-wav';
import { mapPath, cid, tid } from "./material-tools-mocks";

const conversation={conversation_id:cid,material_id:materialId,knowledge_structure_revision:structureRevision,title:'測試對話',created_at:'2026-10-04T00:00:00Z'};

test('material voice text flow saves, cites, reopens and closes',async({page})=>{
 const structure=structureView();await mockKnowledgeMapApi(page,structure);
 const text='堆疊遵循後進先出。',passageId='passage:sha256:'+'a'.repeat(64),claim=structure.concepts[0].claims[0];
 const answer:NonNullable<VoiceTurn['answer']>={schema:'material-answer/v3',text,supported:true,
  paragraphs:[{text,citation_ids:[passageId]}],citations:[{passage_id:passageId,text:claim.text,evidence:claim.evidence}]};
 let saved=false;let turns:VoiceTurn[]=[];
 await page.route('**/v1/materials/*/voice-conversations',r=>{if(r.request().method()==='POST'){saved=true;return json(r,conversation,201);}return json(r,{conversations:saved?[conversation]:[]});});
 await page.route(`**/v1/voice-conversations/${cid}`,r=>json(r,{...conversation,is_current_revision:true,source_resolver:structure.source_resolver,turns}));
 await page.route(`**/v1/voice-conversations/${cid}/turns`,r=>{turns=[{turn_id:tid,mode:'text',question:r.request().postDataJSON().question,answer,status:'ready',audio_url:null,audio_sentences:[],error_code:null}];return json(r,{turn_id:tid},202);});
 await page.goto(mapPath);await page.getByRole('button',{name:'問小幫手',exact:true}).click();
 await page.getByLabel('問題／辨識文字').fill('堆疊是什麼？');await page.getByRole('button',{name:'送出問題',exact:true}).click();
 await expect(page.locator('.voice-answer-text')).toHaveText('堆疊遵循後進先出。');
 await expect(page.locator('.voice-reference-sources').getByRole('button')).toContainText('p.1');
 await page.locator('.voice-reference-sources').getByRole('button').first().click();await expect(page.getByRole('dialog',{name:'教材來源'})).toBeVisible();await page.keyboard.press('Escape');await expect(page.getByRole('dialog',{name:'教材來源'})).toHaveCount(0);await expect(page.getByRole('dialog',{name:'小幫手'})).toBeVisible();
 await page.getByRole('button',{name:'關閉',exact:true}).click();await expect(page.getByLabel('問題／辨識文字')).toHaveCount(0);await expect(page.getByRole('button',{name:'問小幫手',exact:true})).toBeFocused();
 await page.getByRole('button',{name:'問小幫手',exact:true}).click();await page.getByRole('button',{name:'對話紀錄',exact:true}).click();await page.locator(`[data-conversation-id="${cid}"]`).click();await expect(page.locator('.voice-answer-text')).toHaveText('堆疊遵循後進先出。');
 await page.keyboard.press('Escape');await expect(page.getByRole('dialog',{name:'小幫手'})).toHaveCount(0);await expect(page.getByRole('button',{name:'問小幫手',exact:true})).toBeFocused();
});

test('late microphone permission after cancel stops tracks and sends nothing',async({page})=>{
 await mockKnowledgeMapApi(page,structureView());await page.route('**/v1/materials/*/voice-conversations',r=>json(r,{conversations:[]}));
 await page.addInitScript(()=>{let resolve:(value:MediaStream)=>void;Object.assign(window,{stopped:false,allowMic:()=>resolve({getTracks:()=>[{stop:()=>{(window as any).stopped=true;}}]} as unknown as MediaStream)});Object.defineProperty(navigator.mediaDevices,'getUserMedia',{value:()=>new Promise(r=>resolve=r)});});
 await page.goto(mapPath);await page.getByRole('button',{name:'問小幫手',exact:true}).click();await page.getByRole('switch',{name:'語音模式',exact:true}).click();await expect(page.locator('.voice-composer-status')).toContainText('等待麥克風權限');await page.getByRole('switch',{name:'語音模式',exact:true}).click();await page.evaluate(()=>(window as any).allowMic());await expect.poll(()=>page.evaluate(()=>(window as any).stopped)).toBe(true);
 await expect(page.getByRole('switch',{name:'語音模式',exact:true})).toHaveAttribute('aria-checked','false');
});

test('closing a conversation releases every private audio element',async({page})=>{
 const structure=structureView();await mockKnowledgeMapApi(page,structure);
 const text='合成回答';
 const answer:NonNullable<VoiceTurn['answer']>={schema:'material-answer/v3',text,supported:false,paragraphs:[{text,citation_ids:[]}],citations:[]};
 const turns:VoiceTurn[]=[0,1].map(i=>{
  const turnId=`66666666-6666-4666-8666-66666666666${i}`,audioUrl=`/v1/voice-conversations/${cid}/turns/${turnId}/audio`;
  return {turn_id:turnId,mode:'voice',question:'合成問題',answer,status:'ready',error_code:null,audio_url:audioUrl,
   audio_sentences:[{index:0,text,status:'ready',duration_seconds:4,audio_url:audioUrl+'/0'}]};
 });
 const wav = silentWav(4);
 await page.route('**/v1/materials/*/voice-conversations',r=>json(r,{conversations:[conversation]}));
 await page.route(`**/v1/voice-conversations/${cid}`,r=>json(r,{...conversation,is_current_revision:true,source_resolver:structure.source_resolver,turns}));
 await page.route(`**/v1/voice-conversations/${cid}/turns/*/audio`,r=>r.fulfill({status:200,contentType:'audio/wav',body:wav}));
 await page.goto(mapPath);await page.getByRole('button',{name:'問小幫手',exact:true}).click();await page.getByRole('button',{name:'對話紀錄',exact:true}).click();await page.locator(`[data-conversation-id="${cid}"]`).click();await expect(page.locator('.voice-turn audio')).toHaveCount(2);
 await page.evaluate(async()=>{const clips=Array.from(document.querySelectorAll<HTMLAudioElement>('.voice-turn audio'));(window as any).__clips=clips;for(const a of clips)await a.play();});
 expect(await page.evaluate(()=>(window as any).__clips[0].paused)).toBe(true);
 await page.getByRole('button',{name:'關閉',exact:true}).click();
 expect(await page.evaluate(()=>(window as any).__clips.every((a:HTMLAudioElement)=>a.paused&&!a.getAttribute('src')))).toBe(true);
});

test('late permission failure cannot stop a newer voice session',async({page})=>{
 await page.route('**/assets/voice-vad-*.js',route=>route.fulfill({contentType:'text/javascript',body:'export async function createVoiceVad(){return {pause:async()=>{},start:async()=>{},destroy:async()=>{}};}'}));
 await mockKnowledgeMapApi(page,structureView());await page.route('**/v1/materials/*/voice-conversations',r=>json(r,{conversations:[]}));
 await page.addInitScript(()=>{
   let count=0;const state:any={stopped:false};(window as any).micRace=state;
   Object.defineProperty(navigator.mediaDevices,'getUserMedia',{value:()=>new Promise((resolve,reject)=>{count++;if(count===1)state.rejectOld=()=>reject(new Error('old request rejected'));else state.allowNew=()=>resolve({getTracks:()=>[{stop:()=>{state.stopped=true;}}]});})});
   (window as any).AudioContext=class{state='running';resume(){return Promise.resolve();}close(){this.state='closed';return Promise.resolve();}};
 });
 await page.goto(mapPath);await page.getByRole('button',{name:'問小幫手',exact:true}).click();await page.getByRole('switch',{name:'語音模式',exact:true}).click();await expect(page.locator('.voice-composer-status')).toContainText('等待麥克風權限');await page.getByRole('switch',{name:'語音模式',exact:true}).click();await page.getByRole('switch',{name:'語音模式',exact:true}).click();await expect.poll(()=>page.evaluate(()=>typeof (window as any).micRace.allowNew)).toBe('function');await page.evaluate(()=>(window as any).micRace.allowNew());await expect(page.locator('.voice-composer-status')).toContainText('正在聆聽');
 await page.evaluate(()=>(window as any).micRace.rejectOld());expect(await page.evaluate(()=>(window as any).micRace.stopped)).toBe(false);
 await page.getByRole('button',{name:'關閉',exact:true}).click();expect(await page.evaluate(()=>(window as any).micRace.stopped)).toBe(true);
});

test('Voice bubble keeps the page reachable and restores focus when dismissed',async({page},testInfo)=>{
 await mockKnowledgeMapApi(page,structureView());
 await page.route('**/v1/materials/*/voice-conversations',r=>json(r,{conversations:[]}));
 await page.goto(mapPath);
 for(const width of [1920,1440,390]) {
  await page.setViewportSize({width,height:844});const opener=page.getByRole('button',{name:'問小幫手',exact:true});
  // 手機的「問小幫手」收在教材底部頁籤的「更多」裡。
  if(width===390)await page.getByRole('navigation',{name:'教材導覽'}).getByRole('button',{name:'更多',exact:true}).click();
  const before=(await page.locator('.material-rail').boundingBox())!;
  await page.screenshot({path:testInfo.outputPath(`qa-closed-${width}.png`)});await opener.click();
  const bubble=page.getByRole('dialog',{name:'小幫手'});await expect(bubble).toHaveAttribute('aria-modal','false');
  // 桌機是右側抽屜，上緣留 12px；手機是全高面板。教材側欄不因開啟而移動。
  const box=(await bubble.boundingBox())!,rail=(await page.locator('.material-rail').boundingBox())!;
  expect(box.width).toBeLessThanOrEqual(420);expect(box.x).toBeGreaterThanOrEqual(0);expect(box.x+box.width).toBeLessThanOrEqual(width);expect(box.y).toBeGreaterThanOrEqual(width===390?0:8);
  expect(rail.x).toBeCloseTo(before.x,0);expect(rail.width).toBeCloseTo(before.width,0);expect(rail.height).toBeCloseTo(before.height,0);
  if(width>720){const content=(await page.locator('.map-content').boundingBox())!;expect(content.x+content.width).toBeLessThanOrEqual(box.x);}
  await page.screenshot({path:testInfo.outputPath(`qa-open-${width}.png`)});
  await bubble.getByRole('textbox',{name:'問題／辨識文字'}).fill('尚未送出的測試');await page.keyboard.press('Escape');await expect(bubble).toHaveCount(0);
  // 手機選了「問小幫手」後「更多」面板已收起，焦點回到「更多」。
  await expect(width===390?page.getByRole('navigation',{name:'教材導覽'}).getByRole('button',{name:'更多',exact:true}):opener).toBeFocused();
 }
});

test('verified answer paragraphs keep their own citations and open source previews at the right',async({page},testInfo)=>{
 const structure=structureView();await mockKnowledgeMapApi(page,structure);
 const evidence=structure.concepts[0].claims[0].evidence[0];
 await page.context().route(`**/v1/artifacts/${artifactId}`,route=>route.fulfill({contentType:'text/html; charset=utf-8',body:'<!doctype html><html lang="zh-Hant"><body style="font-family:sans-serif;padding:24px"><h1>教材來源 · 第 1 頁</h1><p>堆疊使用後進先出的順序。</p></body></html>'}));
 const answer={schema:'material-answer/v3',text:'依教材回答。補充說明。',supported:true,paragraphs:[{text:'依教材回答。',citation_ids:['verified']},{text:'補充說明。',citation_ids:[]}],citations:[{passage_id:'verified',text:evidence.quote,evidence:[evidence]}]};
 await page.route('**/v1/materials/*/voice-conversations',r=>json(r,{conversations:[conversation]}));
 await page.route(`**/v1/voice-conversations/${cid}`,r=>json(r,{...conversation,is_current_revision:true,source_resolver:structure.source_resolver,turns:[{turn_id:tid,mode:'text',question:'教材說明了什麼？',answer,status:'ready',audio_url:null,audio_sentences:[],error_code:null}]}));
 await page.goto(mapPath);await page.getByRole('button',{name:'問小幫手',exact:true}).click();
 await page.getByRole('button',{name:'對話紀錄',exact:true}).click();await page.locator(`[data-conversation-id="${cid}"]`).click();
 const paragraphs=page.locator('.voice-answer');
 await expect(paragraphs).toHaveCount(2);await expect(paragraphs.first().getByRole('button')).toHaveText('[1]');
 await expect(paragraphs.nth(1)).toHaveText('補充說明。');
 const marker=paragraphs.first().getByRole('button');await marker.click();await expect(page.getByRole('dialog',{name:'教材來源'})).toContainText(evidence.quote);
 const panel=page.getByRole('dialog',{name:'教材來源'});await expect(panel).toBeVisible();
 const sourceLink=panel.getByRole('link',{name:'開啟 PDF 來源頁',exact:true});await expect(sourceLink).toHaveAttribute('href',/#page=1$/);
 const [preview]=await Promise.all([page.waitForEvent('popup'),sourceLink.click()]);
 await expect(preview.getByRole('heading')).toHaveText('教材來源 · 第 1 頁');await preview.close();
 for(const [width,height] of [[1440,900],[1300,900],[1200,900],[1024,768],[390,844]]){
  await page.setViewportSize({width,height});await page.screenshot({path:testInfo.outputPath(`source-panel-${width}.png`)});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
  const box=await panel.boundingBox();expect(box!.x+box!.width).toBeLessThanOrEqual(width);
 }
 await panel.getByRole('button',{name:'關閉',exact:true}).click();await expect(marker).toBeFocused();
});
