import { expect,test,type Page } from '@playwright/test';
import {artifactId,materialId,runId,structureRevision,structureView,mockKnowledgeMapApi,json} from '../fixtures/knowledge-map';
import type { VoiceTurn } from '../../src/features/material-tools/voice/types';
const mapPath=`/materials/${materialId}/runs/${runId}/knowledge-structures/${encodeURIComponent(structureRevision)}`;
const cid='55555555-5555-4555-8555-555555555555';
const tid='66666666-6666-4666-8666-666666666666';
const conversation={conversation_id:cid,material_id:materialId,knowledge_structure_revision:structureRevision,title:'測試對話',created_at:'2026-10-04T00:00:00Z'};
const researchSummary = (work: { research_id:string; query:string; status:string; selection:string[]; run_id:string|null; candidates?:unknown[]; run?:{status:string}; created_at?:string }) => ({
 research_id:work.research_id,query:work.query,status:work.status,selection:work.selection,run_id:work.run_id,
 candidate_count:work.candidates?.length??0,run_status:work.run?.status??null,created_at:work.created_at??'2026-10-06T00:00:00Z',
});

test('material voice text flow saves, cites, reopens and closes',async({page})=>{
 const structure=structureView();await mockKnowledgeMapApi(page,structure);
 const text='堆疊遵循後進先出。',passageId='passage:sha256:'+'a'.repeat(64),claim=structure.concepts[0].claims[0];
 const answer:NonNullable<VoiceTurn['answer']>={schema:'material-answer/v3',text,supported:true,
  paragraphs:[{text,citation_ids:[passageId]}],citations:[{passage_id:passageId,text:claim.text,evidence:claim.evidence}]};
 let saved=false;let turns:VoiceTurn[]=[];
 await page.route('**/v1/materials/*/voice-conversations',r=>{if(r.request().method()==='POST'){saved=true;return json(r,conversation,201);}return json(r,{conversations:saved?[conversation]:[]});});
 await page.route(`**/v1/voice-conversations/${cid}`,r=>json(r,{...conversation,is_current_revision:true,source_resolver:structure.source_resolver,turns}));
 await page.route(`**/v1/voice-conversations/${cid}/turns`,r=>{turns=[{turn_id:tid,mode:'text',question:r.request().postDataJSON().question,answer,status:'ready',audio_url:null,error_code:null}];return json(r,{turn_id:tid},202);});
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

test('research preserves arbitrary source selection and requires irreversible confirmation',async({page})=>{
 await mockKnowledgeMapApi(page,structureView());
 const candidates=Array.from({length:5},(_,i)=>({id:`source-${i}`,kind:i===0?'wikipedia':'paper',title:`官方教材 ${i+1}`,authors:'Fixture',year:2026,url:'https://docs.python.org/3/',doi:null,license:'PSF-2.0',license_url:'https://docs.python.org/3/license.html',version:'3',eligible:true,reason:'可使用',state:'candidate'}));
 Object.assign(candidates[0],{title:'維基百科教材 1',url:'https://zh.wikipedia.org/wiki/Internet',license:'CC-BY-4.0',license_url:'https://creativecommons.org/licenses/by/4.0/',version:'取得時的網頁版本'});
 let value:any={research_id:cid,material_id:materialId,query:'網路通訊',mode:'review',status:'selecting',candidates,selection:[],cursor:null,error_code:null,run_id:null,is_current_revision:true};
 await page.route('**/v1/materials/*/research',r=>r.request().method()==='POST'?json(r,value,202):json(r,{researches:[researchSummary(value)]}));
 await page.route(`**/v1/research/${cid}`,r=>json(r,value));
 await page.route(`**/v1/research/${cid}/actions`,r=>{const b=r.request().postDataJSON();expect(b.selected).toHaveLength(5);value={...value,status:'ready',selection:b.selected,candidates:candidates.map(c=>({...c,state:'ready'}))};return json(r,value);});
 let submits=0;await page.route(`**/v1/research/${cid}/submit`,r=>{expect(r.request().postDataJSON()).toEqual({confirmed:true});submits++;value={...value,status:'submitted',run_id:runId};return json(r,value,202);});
 await page.goto(mapPath);await page.getByRole('link', { name: '找更多資料',exact:true}).click();await expect(page).toHaveURL(new RegExp(`/materials/${materialId}/research$`));await expect(page.getByRole('dialog',{name:'找更多資料'})).toHaveCount(0);await page.locator('.research-card-link').click();
 await page.getByLabel('來源類型',{exact:true}).selectOption('wikipedia');await expect(page.locator('.research-candidates article')).toHaveCount(1);await expect(page.locator('.source-byline')).toContainText('Wikipedia');await page.getByLabel('來源類型',{exact:true}).selectOption('all');
 await page.getByRole('checkbox',{name:'全選可用來源'}).check();
 await page.getByRole('navigation', { name: '教材導覽' }).getByRole('link', { name: '知識地圖',exact:true}).click();await expect(page.locator('.research-panel')).toHaveCount(0);
 await page.getByRole('link', { name: '找更多資料',exact:true}).click();await expect(page.locator('.research-candidates')).toHaveCount(0);await page.locator('.research-card-link').click();await expect(page.locator('.research-candidates input:checked')).toHaveCount(5);
 await page.getByLabel('篩選來源',{exact:true}).fill('官方教材 3');await expect(page.locator('.research-candidates article')).toHaveCount(1);await expect(page.locator('.tool-stage-footer').getByText('已選 5 份來源',{exact:true})).toBeVisible();await page.getByLabel('篩選來源',{exact:true}).clear();await expect(page.getByLabel('想多了解什麼？',{exact:true})).toHaveCount(0);
 await page.getByRole('button',{name:'取得選取的 5 份來源'}).click();
 await expect(page.getByRole('button',{name:'確認加入教材'})).toBeDisabled();await expect(page.getByText('無法撤回新增內容')).toBeVisible();expect(submits).toBe(0);
 await page.getByLabel('我了解加入後不可逆').check();await page.getByRole('button',{name:'確認加入教材'}).click();await expect(page.getByRole('button',{name:'查看教材分析'})).toBeVisible();await expect(page.getByRole('button',{name:'返回找更多資料'})).toBeVisible();await expect(page.getByRole('checkbox',{name:'全選可用來源'})).toHaveCount(0);expect(submits).toBe(1);await page.getByRole('button',{name:'查看教材分析'}).click();await expect(page).toHaveURL(new RegExp(`/runs/${runId}$`));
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
 const wav=Buffer.alloc(44+24000*2*4);wav.write('RIFF',0);wav.writeUInt32LE(wav.length-8,4);wav.write('WAVEfmt ',8);wav.writeUInt32LE(16,16);wav.writeUInt16LE(1,20);wav.writeUInt16LE(1,22);wav.writeUInt32LE(24000,24);wav.writeUInt32LE(48000,28);wav.writeUInt16LE(2,32);wav.writeUInt16LE(16,34);wav.write('data',36);wav.writeUInt32LE(wav.length-44,40);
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


test('supplementary input survives tab switches without submitting a search',async({page})=>{
 await mockKnowledgeMapApi(page,structureView());let searches=0;
 await page.route('**/v1/materials/*/research',r=>{if(r.request().method()==='POST')searches++;return json(r,{researches:[]});});
 await page.goto(mapPath);await page.getByRole('link', { name: '找更多資料',exact:true}).click();await page.getByLabel('想多了解什麼？',{exact:true}).fill('保留尚未送出的需求');
 await page.getByRole('navigation', { name: '教材導覽' }).getByRole('link', { name: '知識地圖',exact:true}).click();await page.getByRole('link', { name: '找更多資料',exact:true}).click();
 await expect(page.getByLabel('想多了解什麼？',{exact:true})).toHaveValue('保留尚未送出的需求');expect(searches).toBe(0);
 await page.setViewportSize({width:390,height:844});expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 // 手機的「找更多資料」「問小幫手」收在教材底部頁籤的「更多」裡。
 await page.getByRole('navigation', { name: '教材導覽' }).getByRole('button',{name:'更多',exact:true}).click();
 await expect(page.getByRole('link', { name: '找更多資料',exact:true})).toHaveAttribute('aria-current', 'page');await expect(page.getByRole('button',{name:'問小幫手',exact:true})).toBeVisible();
 await expect.poll(async()=>{const nav=await page.getByRole('navigation', { name: '教材導覽' }).boundingBox(),selected=await page.getByRole('link', { name: '找更多資料',exact:true}).boundingBox();return !!nav&&!!selected&&selected.x>=nav.x-1&&selected.x+selected.width<=nav.x+nav.width+1;}).toBe(true);
});


test('completed supplementation refreshes the map tab to the current material head',async({page})=>{
 await mockKnowledgeMapApi(page,structureView());
 const nextRun='88888888-8888-4888-8888-888888888888',nextRevision=`knowledge-structure:sha256:${'b'.repeat(64)}`;let reads=0;
 await page.route(`**/v1/materials/${materialId}`,r=>{reads++;return json(r,{schema:'material-library-item/v1',material_id:materialId,source_artifact_id:artifactId,display_name:'測試教材',size_bytes:100,created_at:'2026-10-04T00:00:00Z',head_revision:reads>1?nextRevision:structureRevision,latest_attempt:null,study_sessions:[],available_structures:[{run_id:runId,knowledge_structure_revision:structureRevision,created_at:'2026-10-04T00:00:00Z',status:'succeeded'},{run_id:nextRun,knowledge_structure_revision:nextRevision,created_at:'2026-10-04T00:00:00Z',status:'partial'}]});});
 const work={research_id:cid,material_id:materialId,query:'已完成補充',mode:'review',status:'submitted',candidates:[],selection:[],cursor:null,error_code:null,run_id:nextRun,run:{status:'partial',error_code:null}};
 await page.route('**/v1/materials/*/research',r=>json(r,{researches:[researchSummary(work)]}));await page.route(`**/v1/research/${cid}`,r=>json(r,work));
 await page.goto(`/materials/${materialId}/research`);await page.locator('.research-card-link').click();await expect.poll(()=>reads).toBeGreaterThanOrEqual(2);
 await page.getByRole('navigation', { name: '教材導覽' }).getByRole('link', { name: '知識地圖',exact:true}).click();await expect(page).toHaveURL(new RegExp(`/runs/${nextRun}/knowledge-structures/${encodeURIComponent(nextRevision)}$`));
});


test('material rail lists every item, opens learning progress and keeps keyboard order across material pages',async({page})=>{
 await mockKnowledgeMapApi(page,structureView());
 await page.route('**/v1/materials/*/research',r=>json(r,{researches:[]}));
 await page.route('**/v1/card-sets',r=>json(r,{schema:'card-set-list/v1',card_sets:[]}));
 await page.route(`**/v1/materials/${materialId}/sources`,r=>json(r,{schema:'material-sources/v1',material_id:materialId,sources:[],discard_requested:false}));
 await page.setViewportSize({width:1440,height:900});
 await page.goto(mapPath);const nav=page.getByRole('navigation', { name: '教材導覽' });await expect(nav).toHaveCount(1);await expect(nav.getByRole('link')).toHaveText(['知識地圖','學習進度','翻卡片','聽 Podcast','我的筆記','找更多資料','原始檔案','教材設定']);
 await page.getByRole('link', { name: '找更多資料',exact:true}).click();await page.getByRole('link', { name: '學習進度',exact:true}).click();await expect(page.locator('.review-diagnosis')).toBeVisible();await expect(page).toHaveURL(`${mapPath}/progress`);await expect(page.getByRole('link', { name: '學習進度',exact:true})).toHaveAttribute('aria-current', 'page');
 // 側欄是一般連結：Tab 依序移動，Enter 開啟，換頁後焦點仍在側欄。
 await page.getByRole('link', { name: '學習進度',exact:true}).focus();await page.keyboard.press('Tab');await expect(page.getByRole('link', { name: '翻卡片',exact:true})).toBeFocused();await page.keyboard.press('Enter');await expect(page).toHaveURL(new RegExp(`/materials/${materialId}/concept-cards$`));
 await expect(page.getByRole('link', { name: '翻卡片',exact:true})).toBeFocused();await expect(page.getByRole('link', { name: '翻卡片',exact:true})).toHaveAttribute('aria-current', 'page');
 // 目前的項目用藍底標出，其餘透明。
 await page.mouse.move(1200,450);
 const styles=await nav.getByRole('link').evaluateAll(links=>links.map(e=>getComputedStyle(e).backgroundColor));expect(styles[2]).not.toBe('rgba(0, 0, 0, 0)');expect(styles.filter((_,i)=>i!==2).every(color=>color==='rgba(0, 0, 0, 0)')).toBe(true);
});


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
 await page.route(`**/v1/materials/${materialId}/sources`,r=>json(r,{schema:'material-sources/v1',material_id:materialId,discard_requested:false,sources:names.map((name,i)=>({source_id:`${i+1}1111111-1111-4111-8111-111111111111`,normalization_id:`${i+1}2222222-2222-4222-8222-222222222222`,original_artifact_id:artifactId,original_name:name,origin:i?'research':'upload',media_type:'application/pdf',status:'ready',attempt:1,page_count:2,included:true,error_code:null,normalized_artifact_id:artifactId}))}));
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
 await mockKnowledgeMapApi(page,structureView());await page.clock.install();
 await page.route('**/v1/card-sets',r=>json(r,{schema:'card-set-list/v1',card_sets:[]}));
 const material={schema:'material-library-item/v1',material_id:materialId,source_artifact_id:artifactId,display_name:'測試教材',size_bytes:100,created_at:'2026-10-04T00:00:00Z',head_revision:structureRevision,latest_attempt:null,study_sessions:[],available_structures:[{run_id:runId,knowledge_structure_revision:structureRevision,created_at:'2026-10-04T00:00:00Z',status:'succeeded'}]};
 let release!:()=>void;let held=new Promise<void>(resolve=>release=resolve);let fail=false;
 await page.route(`**/v1/materials/${materialId}`,async r=>{await held;return fail?json(r,{schema:'api-error/v1',request_id:materialId,reason_code:'RESOURCE_NOT_FOUND',retryable:false,message:'Unavailable'},404):json(r,material);});
 await page.goto(`/materials/${materialId}/concept-cards`);await expect(page.locator('.quiet-loading')).toHaveCount(1);await page.clock.runFor(100);await expect(page.getByText('正在讀取教材',{exact:true})).toHaveCount(0);release();
 await expect(page.getByRole('link', { name: '翻卡片',exact:true})).toBeVisible();await expect(page.locator('.quiet-loading')).toHaveCount(0);await page.clock.runFor(500);await expect(page.getByText('正在讀取教材',{exact:true})).toHaveCount(0);
 held=new Promise<void>(resolve=>release=resolve);fail=true;await page.reload();await expect(page.locator('.quiet-loading')).toHaveCount(1);await page.clock.runFor(400);await expect(page.getByText('正在讀取教材',{exact:true})).toBeVisible();await expect(page.locator('.quiet-loading .loading-ring')).toHaveCount(0);release();await expect(page.getByRole('heading',{name:'無法讀取教材',exact:true})).toBeVisible();
});

test('switching tabs reuses the material index while still fetching a fresh copy',async({page})=>{
 await mockKnowledgeMapApi(page,structureView());await page.route('**/v1/card-sets',r=>json(r,{schema:'card-set-list/v1',card_sets:[]}));
 await page.goto(mapPath);await expect(page.locator('.react-flow')).toBeVisible();let reads=0;let release!:()=>void;const held=new Promise<void>(resolve=>release=resolve);
 await page.route(`**/v1/materials/${materialId}`,async r=>{reads++;await held;return r.fulfill({status:500,json:{schema:'api-error/v1',request_id:materialId,reason_code:'INTERNAL_ERROR',retryable:true,message:'Temporary failure'}});});
 await page.getByRole('link', { name: '翻卡片',exact:true}).click();await expect(page.getByRole('link', { name: '翻卡片',exact:true})).toHaveAttribute('aria-current', 'page');await expect.poll(()=>reads).toBe(1);await expect(page.locator('.quiet-loading')).toHaveCount(0);release();await expect(page.getByRole('heading',{name:'無法讀取教材',exact:true})).toBeVisible();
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


test('research collection cards open scoped detail pages and retain task drafts through navigation',async({page})=>{
 await page.setViewportSize({width:1440,height:1000});await mockKnowledgeMapApi(page,structureView());
 const candidates=Array.from({length:4},(_,i)=>({id:`source-${i}`,kind:'official',title:`補充來源 ${i+1}`,authors:'Fixture',year:2026,url:'https://docs.python.org/3/',doi:null,license:'PSF-2.0',license_url:null,version:'3',eligible:true,reason:'fixture',state:'candidate'}));
 const records=[
  {research_id:cid,material_id:materialId,query:'TCP 重傳機制',mode:'review',status:'selecting',candidates,selection:[] as string[],cursor:null,error_code:null,run_id:null as string|null,created_at:'2026-10-06T04:00:00Z',is_current_revision:true,run:undefined as {status:string;error_code:null}|undefined},
  {research_id:tid,material_id:materialId,query:'DNS 查詢流程',mode:'review',status:'submitted',candidates,selection:['source-0'],cursor:null,error_code:null,run_id:runId,created_at:'2026-10-06T03:00:00Z',is_current_revision:true,run:{status:'running',error_code:null}},
  {research_id:'77777777-7777-4777-8777-777777777777',material_id:materialId,query:'HTTP 快取策略',mode:'review',status:'submitted',candidates,selection:['source-1'],cursor:null,error_code:null,run_id:runId,created_at:'2026-10-06T02:00:00Z',is_current_revision:true,run:{status:'succeeded',error_code:null}},
 ];
 let detailReads=0;
 await page.route(`**/v1/materials/${materialId}/research`,r=>json(r,{researches:records.map(researchSummary)}));
 await page.route('**/v1/research/*',r=>{detailReads++;return json(r,records.find(item=>item.research_id===new URL(r.request().url()).pathname.split('/').at(-1)));});
 await page.goto(`/materials/${materialId}/research`);
 const first=page.getByRole('article',{name:records[0].query,exact:true}),progress=page.getByRole('article',{name:records[1].query,exact:true});
 await expect(page.locator('.research-record')).toHaveCount(3);expect(detailReads).toBe(0);
 await expect(page.locator('.research-candidates')).toHaveCount(0);
 // 列表卡只說明選取狀態，不列搜尋找到的候選總數。
 await expect(first).toContainText('已選 0 份');await expect(first).not.toContainText('候選');await expect(progress).toContainText('已送出 1 份');
 const a=(await first.boundingBox())!,b=(await progress.boundingBox())!;expect(b.x).toBeGreaterThan(a.x+a.width);expect(b.y).toBeCloseTo(a.y,0);
 const last=(await page.locator('.research-record').last().boundingBox())!,grid=(await page.locator('.research-records').boundingBox())!;
 const gutter=await page.locator('.research-records').evaluate(el=>el.offsetWidth-el.clientWidth+parseFloat(getComputedStyle(el).paddingRight));
 expect(last.x+last.width).toBeCloseTo(grid.x+grid.width-gutter,0);
 records[1].run!.status='succeeded';await expect(progress.locator('.research-status')).toHaveText('已完成');
 await page.getByLabel('想多了解什麼？',{exact:true}).fill('下一個搜尋草稿');
 await first.getByRole('link',{name:records[0].query,exact:true}).click();
 await expect(page).toHaveURL(new RegExp(`/materials/${materialId}/research/${cid}$`));
 await expect(page.getByRole('link', { name: '找更多資料',exact:true})).toHaveAttribute('aria-current', 'page');
 await expect(page.locator('.research-records')).toHaveCount(0);await expect(page.locator('.research-candidates article')).toHaveCount(4);
 // 內容區扣掉教材側欄後仍用滿寬度。
 const railWidth=(await page.locator('.material-rail').boundingBox())!.width;
 expect((await page.locator('.research-workspace').boundingBox())!.width).toBeGreaterThan(1300-railWidth);
 expect((await page.locator('.research-detail-body').boundingBox())!.width).toBeGreaterThan(1000-railWidth);
 await page.getByRole('checkbox',{name:'選取 補充來源 1',exact:true}).check();await page.getByLabel('篩選來源',{exact:true}).fill('來源 1');
 await page.getByRole('button',{name:'返回找更多資料',exact:true}).click();
 await expect(page).toHaveURL(new RegExp(`/materials/${materialId}/research$`));await expect(page.getByLabel('想多了解什麼？',{exact:true})).toHaveValue('下一個搜尋草稿');
 await expect(first).toContainText('已選 1 份');await expect(page.locator('.research-candidates')).toHaveCount(0);
 await page.goBack();await expect(page).toHaveURL(new RegExp(`/research/${cid}$`));
 await expect(page.getByRole('checkbox',{name:'選取 補充來源 1',exact:true})).toBeChecked();await expect(page.getByLabel('篩選來源',{exact:true})).toHaveValue('來源 1');
 await page.getByRole('button',{name:'返回找更多資料',exact:true}).click();
 await page.getByRole('article',{name:records[2].query,exact:true}).getByRole('button',{name:'查看完成結果',exact:true}).click();
 await expect(page).toHaveURL(new RegExp(`/research/${records[2].research_id}$`));
 await expect(page.getByRole('heading',{name:'補充教材已建立',exact:true})).toBeVisible();
 await page.reload();await expect(page.getByRole('heading',{name:'找更多資料',exact:true})).toBeVisible();
 await page.getByRole('button',{name:'返回找更多資料',exact:true}).click();
 await page.setViewportSize({width:390,height:844});
 const mobileA=(await first.boundingBox())!,mobileB=(await progress.boundingBox())!;expect(mobileB.x).toBeCloseTo(mobileA.x,0);expect(mobileB.y).toBeGreaterThanOrEqual(mobileA.y+mobileA.height);
 await first.getByRole('link').click();await expect(page.locator('.research-candidates article')).toHaveCount(4);
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(390);
});

for (const width of [1536, 1024, 390]) test(`verified source pagination follows every long title at ${width}px`, async ({ page }) => {
 await page.setViewportSize({width,height:width===390?844:1024});
 await mockKnowledgeMapApi(page,structureView());
 const work={research_id:cid,material_id:materialId,query:'已核對來源分頁',status:'searching',selection:[],run_id:null,error_code:null,created_at:'2026-10-01T00:00:00Z',
  candidates:Array.from({length:13},(_,i)=>({id:`source-${i}`,kind:'paper',title:i%3===0?'Исследование вероятностных моделей и механизмов обучения с очень длинным названием '.repeat(4):`核對來源 ${i+1}`,authors:'Test',year:2026,url:`https://example.org/paper/${i}`,license:'CC BY',license_url:null,eligible:true,state:'candidate'})),
  progress:{stage:'reading',summary:'',finish_reason:null,waiting_until:null,topics:[],total_topics:3,completed_topics:1}};
 await page.route(`**/v1/research/${cid}`,r=>json(r,work));
 await page.goto(`/materials/${materialId}/research/${cid}`);
 const found=page.getByRole('region',{name:'已核對來源',exact:true});
 const cards=found.getByRole('article'),pagination=found.getByRole('navigation',{name:'來源分頁'});
 await expect(cards).toHaveCount(10);
 await expect(pagination).toBeVisible();
 const bounds=await cards.evaluateAll(elements=>elements.map(element=>element.getBoundingClientRect().bottom));
 expect((await pagination.boundingBox())!.y).toBeGreaterThanOrEqual(Math.max(...bounds));
 await pagination.getByRole('button',{name:'下一頁',exact:true}).click();
 await expect(cards).toHaveCount(3);
 await expect(cards.first()).toContainText(work.candidates[10].title);
 await expect(pagination).toContainText('11–13 / 已載入 13 份');
 await pagination.getByRole('button',{name:'上一頁',exact:true}).click();
 await expect(cards).toHaveCount(10);
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(width);
});

test('research deletion follows the shared menu pattern, cancels safely and cannot be resurrected by a late list',async({page})=>{
 await mockKnowledgeMapApi(page,structureView());
 const work={research_id:cid,material_id:materialId,query:'待刪除查詢',status:'searching',selection:[] as string[],run_id:null,candidates:[],mode:'review',created_at:'2026-10-06T00:00:00Z'};
 let deleted=false,deletes=0,holdNext=false,held=false,release!:()=>void;const late=new Promise<void>(resolve=>release=resolve);
 await page.route(`**/v1/materials/${materialId}/research`,async r=>{const snapshot={researches:deleted?[]:[researchSummary(work)]};if(holdNext&&!held){held=true;await late;}return json(r,snapshot);});
 await page.route(`**/v1/research/${cid}`,r=>{
  if(r.request().method()==='DELETE'){deletes++;if(deletes===1)return json(r,{schema:'api-error/v1',request_id:materialId,reason_code:'INTERNAL_ERROR',retryable:true,message:'Try again'},500);deleted=true;return json(r,{research_id:cid,status:'deleted'});}
  return deleted?json(r,{schema:'api-error/v1',request_id:materialId,reason_code:'RESOURCE_NOT_FOUND',retryable:false,message:'Not found'},404):json(r,work);
 });
 await page.goto(`/materials/${materialId}/research`);
 const management=page.getByRole('button',{name:'管理查詢「待刪除查詢」',exact:true});
 await management.click();await page.keyboard.press('Escape');await expect(management).toBeFocused();
 await management.click();await page.getByRole('button',{name:'刪除查詢',exact:true}).click();
 const confirmation=page.getByRole('group',{name:'刪除查詢「待刪除查詢」確認'});
 await expect(confirmation.getByRole('button',{name:'取消',exact:true})).toBeFocused();
 await expect(confirmation).toContainText('來源檔案');await confirmation.getByRole('button',{name:'取消',exact:true}).click();expect(deletes).toBe(0);
 await management.click();await page.getByRole('button',{name:'刪除查詢',exact:true}).click();
 await confirmation.getByRole('button',{name:'確認刪除查詢',exact:true}).click();await expect(confirmation.getByRole('alert')).toBeVisible();
 holdNext=true;await expect.poll(()=>held).toBe(true);
 await confirmation.getByRole('button',{name:'確認刪除查詢',exact:true}).dblclick();await expect(page.locator('.research-record')).toHaveCount(0);expect(deletes).toBe(2);
 release();await page.waitForTimeout(300);await expect(page.locator('.research-record')).toHaveCount(0);await expect(page.locator('.collection-summary')).toBeFocused();
 await page.goto(`/materials/${materialId}/research/${cid}`);await expect(page.getByRole('heading',{name:'無法讀取查詢',exact:true})).toBeVisible();await expect(page.locator('.research-candidates')).toHaveCount(0);
 await page.getByRole('button',{name:'返回找更多資料',exact:true}).click();await expect(page.locator('.research-record')).toHaveCount(0);
});

test('research detail rejects a foreign material and late reads cannot replace another detail',async({page})=>{
 await mockKnowledgeMapApi(page,structureView());
 const work={research_id:cid,material_id:tid,query:'其他教材的查詢',mode:'review',status:'selecting',selection:[],candidates:[],cursor:null,error_code:null,run_id:null,created_at:'2026-10-06T00:00:00Z'};
 await page.route(`**/v1/materials/${materialId}/research`,r=>json(r,{researches:[]}));
 await page.route(`**/v1/research/${cid}`,r=>json(r,work));
 await page.goto(`/materials/${materialId}/research/${cid}`);await expect(page.getByRole('heading',{name:'找不到這筆找資料紀錄',exact:true})).toBeVisible();await expect(page.getByRole('heading',{name:work.query,exact:true})).toHaveCount(0);
 let release!:()=>void;const delayed=new Promise<void>(resolve=>release=resolve);
 await page.route(`**/v1/research/${tid}`,async r=>{await delayed;return json(r,{...work,material_id:materialId,research_id:tid,query:'晚到的查詢'});});
 await page.goto(`/materials/${materialId}/research/${tid}`);await page.getByRole('button',{name:'返回找更多資料',exact:true}).click();
 release();await page.waitForTimeout(200);await expect(page.getByRole('heading',{name:'晚到的查詢',exact:true})).toHaveCount(0);await expect(page.locator('.research-detail')).toHaveCount(0);
});

test('supplement requires editable scope confirmation before creating research',async({page})=>{
 await mockKnowledgeMapApi(page,structureView());let searches=0,plans=0;
 const proposal={title:'停止與求助',goals:['了解何時求助'],topics:['信心：如何判斷不確定性','停止：何時結束重試']};
 let scope:any={topic_id:tid,material_id:materialId,request:'代理何時停止並詢問人類？',proposal,version:2,status:'ready',research_id:null,error_code:null};
 const work={research_id:cid,material_id:materialId,query:scope.request,mode:'review',status:'searching',selection:[],candidates:[],cursor:null,error_code:null,run_id:null,created_at:'2026-10-06T00:00:00Z'};
 await page.route(`**/v1/materials/${materialId}/research`,r=>{expect(r.request().method()).toBe('GET');return json(r,{researches:searches?[researchSummary(work)]:[]});});
 await page.route('**/v1/topics',r=>{if(r.request().method()==='POST'){plans++;expect(r.request().postDataJSON()).toEqual({request:scope.request,material_id:materialId});expect(r.request().headers()['idempotency-key']).toBeTruthy();return json(r,scope,202);}return json(r,{topics:[]});});
 await page.route(`**/v1/topics?material_id=${materialId}`,r=>json(r,{topics:plans?[scope]:[]}));
 await page.route(`**/v1/topics/${tid}`,r=>json(r,scope));
 await page.route(`**/v1/topics/${tid}/approve`,r=>{searches++;expect(r.request().postDataJSON().proposal.topics[1]).toBe('停止：重試沒有進展時交由人類判斷');scope={...scope,status:'approved',research_id:cid,version:3};return json(r,scope);});
 await page.route(`**/v1/research/${cid}`,r=>json(r,work));
 await page.goto(`/materials/${materialId}/research`);await page.getByLabel('想多了解什麼？',{exact:true}).fill(scope.request);await page.getByRole('button',{name:'產生搜尋範圍',exact:true}).click();
  await expect(page).toHaveURL(new RegExp(`/materials/${materialId}/research/scopes/${tid}$`));await expect(page.getByRole('heading',{name:'確認學習範圍',exact:true})).toBeVisible();expect(plans).toBe(1);expect(searches).toBe(0);
 await page.reload();await expect(page.getByLabel('想了解的細節 2',{exact:true})).toHaveValue('何時結束重試');expect(searches).toBe(0);
 await page.getByLabel('想了解的細節 2',{exact:true}).fill('重試沒有進展時交由人類判斷');
 await page.getByRole('button',{name:'確認範圍並搜尋',exact:true}).click();await expect(page).toHaveURL(new RegExp(`/research/${cid}$`));expect(searches).toBe(1);
 await page.getByRole('button',{name:'返回找更多資料',exact:true}).click();await expect(page.locator('.research-card-link')).toHaveCount(1);
 await expect(page.getByRole('button',{name:'查看搜尋範圍',exact:true})).toHaveCount(0);
});

test('research history scrolls inside its list and detail actions remain reachable through page scrolling',async({page})=>{
 await mockKnowledgeMapApi(page,structureView());
 const candidates=Array.from({length:24},(_,i)=>({id:`source-${i}`,kind:'official',title:`補充來源 ${i+1}`,authors:'Fixture',year:2026,url:'https://docs.python.org/3/',doi:null,license:'PSF-2.0',license_url:null,version:'3',eligible:true,reason:'fixture',state:'ready'}));
 let status='selecting';
 const detail=()=>({research_id:cid,material_id:materialId,query:'TCP 補充查詢',mode:'review',status,candidates,selection:status==='selecting'?[]:candidates.map(c=>c.id),cursor:null,error_code:null,run_id:status==='submitted'?runId:null,run:status==='submitted'?{status:'succeeded',error_code:null}:undefined,created_at:'2026-10-06T00:00:00Z',is_current_revision:true});
 const records=Array.from({length:36},(_,i)=>({...researchSummary(detail()),research_id:i?`${String(i).padStart(8,'0')}-1111-4111-8111-111111111111`:cid,query:`補充查詢 ${i+1}`}));
 await page.route(`**/v1/materials/${materialId}/research`,r=>json(r,{researches:records}));
 await page.route(`**/v1/research/${cid}`,r=>json(r,detail()));
 for(const [width,height] of [[1280,720],[1366,768],[1920,1080]]) {
  await page.setViewportSize({width,height});await page.goto(`/materials/${materialId}/research`);
  await expect(page.locator('.research-record')).toHaveCount(36);
  const grid=page.getByRole('region',{name:'補充搜尋紀錄',exact:true});
  expect(await page.evaluate(()=>document.documentElement.scrollHeight)).toBeLessThanOrEqual(height);
  expect((await page.locator('.research-record').first().boundingBox())!.height).toBeLessThan(230);
  await grid.evaluate(el=>{el.scrollTop=el.scrollHeight;});
  expect(await grid.evaluate(el=>el.scrollTop)).toBeGreaterThan(0);expect(await page.evaluate(()=>scrollY)).toBe(0);
  for(const next of ['selecting','ready','normalizing','submitted']) {
   status=next;await page.goto(`/materials/${materialId}/research/${cid}`);
   await expect(page.locator('.research-candidates article')).toHaveCount(10);
   const sources=page.locator('.research-candidates');
   await sources.locator('article').last().scrollIntoViewIfNeeded();
   await expect(sources.locator('article').last()).toBeInViewport();
   const action=page.getByRole('button',{name:next==='ready'?'確認加入教材':next==='submitted'?'查看教材分析':next==='normalizing'?'停止處理':'取得選取的 0 份來源',exact:true});
   await action.scrollIntoViewIfNeeded();
   await expect(action).toBeInViewport();
   expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(width);
   if(next==='ready') await expect(page.getByLabel('我了解加入後不可逆')).toBeVisible();
  }
 }
 await page.setViewportSize({width:390,height:844});status='selecting';await page.goto(`/materials/${materialId}/research/${cid}`);
 await expect(page.locator('.research-candidates article')).toHaveCount(10);expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(390);
});

test('compact research workflow navigates available stages without changing the server workflow',async({page})=>{
 await page.setViewportSize({width:1366,height:768});await mockKnowledgeMapApi(page,structureView());
 const candidate=(i:number)=>({id:`s${i}`,kind:'official',title:`來源 ${i}`,authors:'Fixture',year:2026,url:'https://docs.python.org/3/',doi:null,license:'PSF-2.0',license_url:null,version:'3',eligible:true,reason:'fixture',state:'candidate'});
 let work:any={research_id:cid,material_id:materialId,query:'流程導覽測試',mode:'review',status:'selecting',candidates:[0,1,2,3].map(candidate),selection:[],cursor:'next',error_code:null,run_id:null,is_current_revision:true,created_at:'2026-10-06T00:00:00Z'};
 const actions:any[]=[];let submits=0;
 await page.route(`**/v1/research/${cid}`,r=>json(r,work));
 await page.route(`**/v1/materials/${materialId}/research`,r=>json(r,{researches:[researchSummary(work)]}));
 await page.route(`**/v1/research/${cid}/actions`,r=>{const body=r.request().postDataJSON();actions.push(body);if(body.action==='more')work={...work,status:'searching'};else if(body.action==='acquire')work={...work,status:'acquiring',selection:body.selected};return json(r,work);});
 await page.route(`**/v1/research/${cid}/submit`,r=>{expect(r.request().postDataJSON()).toEqual({confirmed:true});submits++;work={...work,status:'submitted',run_id:runId,run:{status:'pending',error_code:null}};return json(r,work,202);});
 await page.goto(`/materials/${materialId}/research/${cid}`);
 const nav=page.getByRole('list',{name:'找更多資料流程'}),selection=nav.getByRole('listitem').filter({hasText:'選來源'}),add=nav.getByRole('listitem').filter({hasText:'補充教材'});
 await expect(selection).toHaveAttribute('aria-current','step');await expect(nav.getByRole('listitem')).toHaveText(['說出想學的','確認觀念與細節','3選來源','4補充教材']);
 expect(await page.locator('.research-candidates').evaluate(el=>getComputedStyle(el).gridTemplateColumns.split(' ').length)).toBe(3);
 await expect(page.locator('.source-picker-filters').getByRole('button',{name:'已選 0 個'})).toHaveAttribute('aria-pressed','false');
 await expect(page.getByText('可加入',{exact:true})).toHaveCount(0);
 await expect(page.getByRole('button',{name:'取消全選',exact:true})).toHaveCount(0);
 await expect(page.locator('.source-pagination')).toHaveCount(0);
 const sidebar=(await nav.boundingBox())!,body=(await page.locator('.research-detail-body').boundingBox())!;
 expect(sidebar.y+sidebar.height).toBeLessThanOrEqual(body.y);
 await page.getByRole('checkbox',{name:'選取 來源 0',exact:true}).check();await page.getByRole('button',{name:/^已選 /}).click();await expect(page.locator('.research-candidates article')).toHaveCount(1);
 await expect(page.getByRole('checkbox',{name:'選取 來源 0',exact:true})).toBeChecked();await expect(page.locator('.research-candidates article')).toHaveCount(1);await page.getByRole('button',{name:/^已選 /}).click();
 await page.getByLabel('篩選來源',{exact:true}).fill('來源 0');await expect(page.locator('.research-candidates article')).toHaveCount(1);expect(actions).toHaveLength(0);
 await expect(selection).toHaveAttribute('aria-current','step');await expect(page.getByLabel('篩選來源',{exact:true})).toHaveValue('來源 0');
 await page.getByRole('button',{name:'取得選取的 1 份來源',exact:true}).click();await expect(page.getByRole('button',{name:'停止處理',exact:true})).toBeVisible();expect(actions[0]).toEqual({action:'acquire',selected:['s0']});
 work={...work,status:'ready',candidates:work.candidates.map((c:any)=>c.id==='s0'?{...c,state:'ready'}:c)};
 await expect(page.getByRole('button',{name:'確認加入教材',exact:true})).toBeVisible();await expect(add).toHaveAttribute('aria-current','step');await expect(page.getByLabel('我了解加入後不可逆')).toBeVisible();
 await page.getByRole('button',{name:'調整來源',exact:true}).click();await page.getByLabel('篩選來源',{exact:true}).clear();await page.getByRole('checkbox',{name:'選取 來源 1',exact:true}).check();await expect(selection).toHaveAttribute('aria-current','step');expect(actions).toHaveLength(1);
 await page.getByRole('button',{name:'取消調整',exact:true}).click();await expect(page.getByRole('button',{name:'確認加入教材',exact:true})).toBeDisabled();await page.getByLabel('我了解加入後不可逆').check();await page.getByRole('button',{name:'確認加入教材',exact:true}).click();
 await expect(page.getByRole('heading',{name:'正在建立補充教材',exact:true})).toBeVisible();await expect(add).toHaveAttribute('aria-current','step');await expect(nav.locator('li.is-complete')).toHaveCount(3);expect(submits).toBe(1);
 await expect(page.getByRole('button',{name:'調整來源',exact:true})).toHaveCount(0);await expect(page.getByRole('checkbox',{name:/選取 來源/})).toHaveCount(0);
 work.run.status='succeeded';await expect(nav.locator('li.is-complete')).toHaveCount(4);
 await page.setViewportSize({width:390,height:844});await expect(nav).toBeVisible();await expect(add).toHaveClass('is-complete');
 expect(await page.locator('.research-candidates').evaluate(el=>getComputedStyle(el).gridTemplateColumns.split(' ').length)).toBe(1);expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(390);
});

test('research source comparison has a single toolbar, tri-state select-all and only exception badges',async({page})=>{
 await page.setViewportSize({width:1440,height:900});await mockKnowledgeMapApi(page,structureView());
 const candidates=Array.from({length:4},(_,i)=>({id:`s${i}`,kind:i===0?'official':'paper',title:`來源 ${i}：網路協定的重要條件與設計取捨`,authors:'完整作者與出版資訊'.repeat(12),year:2026,url:'https://docs.python.org/3/',doi:null,license:'PSF-2.0',license_url:null,version:'3',eligible:i!==2,reason:'fixture',state:i===3?'failed':'candidate',...(i===3?{error_code:'RESEARCH_DOWNLOAD_FAILED'}:{})}));
 let work:any={research_id:cid,material_id:materialId,query:'來源比較',mode:'review',status:'selecting',candidates,selection:[],cursor:null,error_code:null,run_id:null,is_current_revision:true,created_at:'2026-10-06T00:00:00Z'};
 const actions:any[]=[];await page.route(`**/v1/research/${cid}`,r=>json(r,work));
 await page.route(`**/v1/research/${cid}/actions`,r=>{const body=r.request().postDataJSON();actions.push(body);work={...work,status:'acquiring',selection:body.selected};return json(r,work);});
 await page.goto(`/materials/${materialId}/research/${cid}`);
 const toolbar=page.locator('.source-picker-filters'),all=toolbar.getByRole('checkbox',{name:'全選可用來源',exact:true}),only=toolbar.getByRole('button',{name:/^已選 /});
 await expect(all).toBeVisible();await expect(toolbar.getByLabel('來源類型')).toBeVisible();await expect(toolbar.getByLabel('篩選來源',{exact:true})).toBeVisible();
 await expect(page.getByText('可加入',{exact:true})).toHaveCount(0);await expect(page.getByText('取得失敗',{exact:true})).toBeVisible();
 await expect(page.getByRole('checkbox',{name:`選取 ${candidates[2].title}`,exact:true})).toHaveCount(0);
 const input=(await toolbar.getByLabel('篩選來源',{exact:true}).boundingBox())!;
 for(const field of [all,only,toolbar.getByLabel('來源類型')]){const box=(await field.boundingBox())!;expect(box.y).toBeGreaterThanOrEqual(input.y);expect(box.y+box.height).toBeLessThanOrEqual(input.y+input.height+1);}
 await toolbar.getByLabel('篩選來源',{exact:true}).fill('來源 0');await all.check();await expect(page.locator('.tool-stage-footer')).toContainText('已選 3 份來源');
 await expect(only).toHaveText('已選 3 個');
 await toolbar.getByLabel('篩選來源',{exact:true}).clear();await toolbar.getByLabel('來源類型').selectOption('paper');await only.click();await expect(only).toHaveAttribute("aria-pressed","true");await expect(page.locator('.research-candidates article')).toHaveCount(2);
 await all.uncheck();await expect(page.locator('.tool-stage-footer')).toContainText('已選 0 份來源');await expect(page.locator('.research-candidates article')).toHaveCount(0);
 await only.click();await expect(only).toHaveAttribute("aria-pressed","false");await toolbar.getByLabel('來源類型').selectOption('all');await page.getByRole('checkbox',{name:`選取 ${candidates[0].title}`,exact:true}).check();expect(await all.evaluate((el:HTMLInputElement)=>el.indeterminate)).toBe(true);
 await all.check();expect(await all.evaluate((el:HTMLInputElement)=>el.indeterminate)).toBe(false);await expect(all).toBeChecked();
 for(const [width,columns] of [[1920,3],[1366,3],[390,1]]) {
  await page.setViewportSize({width,height:900});
  expect(await page.locator('.research-candidates').evaluate(el=>getComputedStyle(el).gridTemplateColumns.split(' ').length)).toBe(columns);
  const metadata=page.locator('.source-byline').first();expect((await metadata.boundingBox())!.height).toBeLessThan(25);await expect(metadata).toHaveAttribute('title',`官方教學 · ${candidates[0].authors} · 2026`);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(width);
 }
 await page.getByRole('button',{name:'取得選取的 3 份來源',exact:true}).click();expect(actions).toEqual([{action:'acquire',selected:['s0','s1','s3']}]);
});


test('verified answer paragraphs keep their own citations and open source previews at the right',async({page},testInfo)=>{
 const structure=structureView();await mockKnowledgeMapApi(page,structure);
 const evidence=structure.concepts[0].claims[0].evidence[0];
 await page.context().route(`**/v1/artifacts/${artifactId}`,route=>route.fulfill({contentType:'text/html; charset=utf-8',body:'<!doctype html><html lang="zh-Hant"><body style="font-family:sans-serif;padding:24px"><h1>教材來源 · 第 1 頁</h1><p>堆疊使用後進先出的順序。</p></body></html>'}));
 const answer={schema:'material-answer/v3',text:'依教材回答。補充說明。',supported:true,paragraphs:[{text:'依教材回答。',citation_ids:['verified']},{text:'補充說明。',citation_ids:[]}],citations:[{passage_id:'verified',text:evidence.quote,evidence:[evidence]}]};
 await page.route('**/v1/materials/*/voice-conversations',r=>json(r,{conversations:[conversation]}));
 await page.route(`**/v1/voice-conversations/${cid}`,r=>json(r,{...conversation,is_current_revision:true,source_resolver:structure.source_resolver,turns:[{turn_id:tid,mode:'text',question:'教材說明了什麼？',answer,status:'ready',audio_url:null,error_code:null}]}));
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
