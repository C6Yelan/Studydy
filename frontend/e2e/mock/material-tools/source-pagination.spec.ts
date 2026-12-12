/**
 * 驗證來源清單的分頁與捲動。
 *
 * 涵蓋情境：換頁時保留選取、手機研究詳情可完整捲動，以及不同版面的來源清單。
 * 測試環境：以 mock API 回應驅動前端。
 */

import { expect, test } from '@playwright/test';
import { materialId, structureView, mockKnowledgeMapApi, json } from '../../fixtures/knowledge-map';

const researchId = '55555555-5555-4555-8555-555555555555';
const topicId = '77777777-7777-4777-8777-777777777777';
const source = (i: number) => ({ id: `source-${i}`, kind: i % 2 ? 'paper' : 'web', title: `Agent 來源 ${i}`,
  authors: 'Fixture', year: 2026, url: 'https://example.org/agent', doi: null, license: 'CC-BY-4.0',
  license_url: null, version: '1', eligible: true, reason: 'fixture', state: 'candidate' });

for (const mode of ['research', 'topic']) test(`${mode} paginates sources and retains selection across pages`, async ({ page }) => {
  await mockKnowledgeMapApi(page, structureView());
  const work: any = { research_id: researchId, material_id: mode === 'research' ? materialId : null,
    query: 'Agent', mode: 'review', approved_scope: { title: 'Agent', goals: ['工具呼叫'], topics: ['Agent'] }, status: 'selecting', candidates: Array.from({ length: 23 }, (_, i) => source(i)),
    selection: [], cursor: null, error_code: null, run_id: null, is_current_revision: true };
  let requests = 0;
  await page.route(`**/v1/research/${researchId}`, r => json(r, work));
  await page.route(`**/v1/research/${researchId}/actions`, r => { requests++; return json(r, work); });
  const topic = () => ({ topic_id: topicId, request: 'Agent', version: 3, status: 'approved', error_code: null,
    proposal: { title: 'Agent', goals: ['工具呼叫'], topics: ['Agent'] }, research_id: researchId, research: work });
  await page.route('**/v1/topics', r => json(r, { topics: [] }));
  await page.route(`**/v1/topics/${topicId}`, r => json(r, topic()));
  await page.goto(mode === 'research' ? `/materials/${materialId}/research/${researchId}` : `/topics/${topicId}`);
  const pager = page.getByRole('navigation', { name: '來源分頁' });
  await expect(page.locator('.research-candidates article')).toHaveCount(10);
  await page.getByRole('checkbox', { name: '選取 Agent 來源 0', exact: true }).check();
  await pager.getByRole('button', { name: '第 2 頁', exact: true }).click();
  await page.getByRole('checkbox', { name: '選取 Agent 來源 19', exact: true }).check();
  await pager.getByRole('button', { name: '上一頁', exact: true }).click();
  await expect(page.getByRole('checkbox', { name: '選取 Agent 來源 0', exact: true })).toBeChecked();
  await pager.getByRole('button', { name: '第 3 頁', exact: true }).click();
  await expect(pager.getByRole('button', { name: '第 3 頁', exact: true })).toHaveAttribute('aria-current', 'page');
  await expect(page.locator('.research-candidates article')).toHaveCount(3);
  await expect(pager.getByRole('button', { name: '下一頁', exact: true })).toBeDisabled();
  await page.getByRole('checkbox', { name: '選取 Agent 來源 22', exact: true }).check();
  // 研究結束後只能選取現有來源，不再有手動補查的按鈕，翻頁與勾選也不送出請求。
  await expect(page.getByRole('button', { name: '依缺口繼續研究', exact: true })).toHaveCount(0);
  expect(requests).toBe(0);
  await page.getByRole('button', { name: /^已選 / }).click();
  await expect(page.locator('.research-candidates article')).toHaveCount(3);
  await expect(page.locator('.research-candidates input:checked')).toHaveCount(3);
  await page.getByRole('button', { name: /^已選 / }).click();
  await pager.getByRole('button', { name: '第 3 頁', exact: true }).click();
  await page.getByLabel('來源類型', { exact: true }).selectOption('paper');
  await expect(pager.getByRole('button', { name: '第 1 頁', exact: true })).toHaveAttribute('aria-current', 'page');
  await expect(pager).toContainText('已載入 11 份');
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await pager.scrollIntoViewIfNeeded();
});

test('phone research detail scrolls its whole read-only source list above the tab bar', async ({ page }) => {
  await mockKnowledgeMapApi(page, structureView());
  const candidates = Array.from({ length: 7 }, (_, i) => source(i));
  const work: any = { research_id: researchId, material_id: materialId,
    query: 'Agent', mode: 'review', approved_scope: { title: 'Agent', goals: ['工具呼叫'], topics: ['Agent'] }, status: 'ready', candidates,
    selection: candidates.map(c => c.id), cursor: null, error_code: null, run_id: null, is_current_revision: true };
  await page.route(`**/v1/research/${researchId}`, r => json(r, work));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/materials/${materialId}/research/${researchId}`);
  await expect(page.locator('.source-picker.is-readonly .research-candidates article')).toHaveCount(7);
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  // 捲到底時最後一筆完整露出在底部頁籤上方，而且點得到。
  const last = page.locator('.research-candidates article').last();
  await expect(last).toBeInViewport({ ratio: 1 });
  const tabs = (await page.getByRole('navigation', { name: '教材導覽', exact: true }).boundingBox())!;
  const box = (await last.boundingBox())!;
  expect(box.y + box.height).toBeLessThanOrEqual(tabs.y);
  await last.click({ trial: true });
});

for (const mode of ['research', 'topic'] as const) {
 for (const width of [1536, 1024, 390]) {
  const title = mode === 'research' ? 'verified source pagination follows every long title' : 'verified topic source pagination follows long titles';
  test(`${title} at ${width}px`, async ({ page }) => {
   await page.setViewportSize({ width, height: width === 390 ? 844 : 1024 });
   await mockKnowledgeMapApi(page, structureView());
   const work = {
    research_id: researchId, material_id: mode === 'research' ? materialId : null,
    query: mode === 'research' ? '已核對來源分頁' : 'TCP',
    status: 'searching', selection: [], run_id: null, error_code: null,
    ...(mode === 'research' ? { created_at: '2026-10-01T00:00:00Z' } : {}),
    candidates: Array.from({length:13},(_,i)=>({id:`source-${i}`,kind:'paper',title:i%3===0?'Исследование вероятностных моделей и механизмов обучения с очень длинным названием '.repeat(4):`核對來源 ${i+1}`,authors:'Test',year:2026,url:`https://example.org/paper/${i}`,license:'CC BY',license_url:null,eligible:true,state:'candidate'})),
    progress:{stage:'reading',completed:13,total:14,unit:'sources',started_at:'2026-10-01T00:00:00Z',
     summary:'',finish_reason:null,waiting_until:null,topics:[],total_topics:3,completed_topics:1,
     topic_progress:['SYN','SYN-ACK','ACK'].map((topic,topic_index)=>({
      topic,topic_index,status:topic_index===0?'completed':'reading',available_source_count:topic_index===0?13:0,
     }))},
   };
   if (mode === 'research') {
    await page.route(`**/v1/research/${researchId}`, route => json(route, work));
    await page.goto(`/materials/${materialId}/research/${researchId}`);
   } else {
    const topic = { topic_id: topicId, request: 'TCP', version: 3, status: 'approved', research_id: researchId, error_code: null,
     proposal: { title: 'TCP 入門', goals: ['理解握手，不討論進階壅塞演算法'], topics: ['SYN、SYN-ACK、ACK'] },
     research: work,
    };
    await page.route('**/v1/materials', route => json(route, { schema: 'material-library/v1', materials: [] }));
    await page.route('**/v1/topics', route => json(route, { topics: [topic] }));
    await page.route(`**/v1/topics/${topicId}`, route => json(route, topic));
    await page.goto(`/topics/${topicId}`);
   }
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
   if (mode === 'research') {
    await pagination.getByRole('button',{name:'上一頁',exact:true}).click();
    await expect(cards).toHaveCount(10);
   }
   expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(width);
  });
 }
}
