/**
 * 驗證概念卡在瀏覽器 Canvas 上的繪製與閱讀。
 *
 * 涵蓋情境：桌機與手機排版、長文與公式、素材載入失敗、來源查閱與圖卡快取。
 * 測試環境：以 card-mocks.ts 模擬卡組 API，並以 visual-concept-cards 與 canvas-cards 測試輔助檔提供樣本及檢查繪製結果。
 */

import { cardDrawing, drawnText, expectCardTextFits } from "../../fixtures/canvas-cards";
import { visualCases, visualCase } from "../../fixtures/visual-concept-cards";
import type { CardDesign } from "../../../src/api/contracts";
import { expect, test } from "@playwright/test";
import { materialId, sessionId, structureView, json } from "../../fixtures/knowledge-map";
import { cardSetId, showCardBack, openSources, showCardList, sourceDesign, mockCards } from "./card-mocks";

for (const sample of ["general", "prerequisite", "contrast", "part_of", "application", "example", "process-fallback", "code", "formula", "unresolved-evidence"] as const) {
  test(`visual concept card: ${sample} has grounded, portable desktop/mobile artwork`, async ({ page }) => {
    const { view, setDesigns } = await mockCards(page, { saved: true });
    const [source, target] = view.concepts;
    const relation = view.relations[0];
    source.label = "堆疊（Stack）";
    source.claims[0].text = "堆疊遵循後進先出（LIFO）：最後放入的元素最先被取出。";
    if (sample === "prerequisite") {
      source.label = "索引"; target.label = "陣列存取";
      source.claims[0].text = "索引用來指定陣列中的元素位置。";
      relation.learner_reason = "使用索引存取陣列元素前，需要理解索引所代表的位置。";
    } else if (sample === "contrast") {
      relation.type = "contrast"; target.label = "佇列（Queue）";
      target.claims[0].text = "佇列遵循先進先出（FIFO）。";
      relation.learner_reason = "堆疊後進先出；佇列先進先出。教材對照的是取出順序。";
    } else if (sample === "part_of") {
      relation.type = "part_of"; source.label = "節點"; target.label = "鏈結串列";
      source.claims[0].text = "鏈結串列由節點組成；各節點保存資料與指向下一節點的連結。";
      relation.learner_reason = "節點是鏈結串列的組成部分。";
    } else if (sample === "application" || sample === "example") {
      relation.type = sample; target.label = sample === "application" ? "復原操作" : "書本堆疊";
      relation.learner_reason = sample === "application" ? "復原操作以堆疊保存動作，先復原最近的動作。" : "書本堆疊是後進先出的具體實例。";
    } else if (sample === "code" || sample === "formula") {
      view.relations = [];
      source.label = sample === "code" ? "陣列索引" : "等差級數";
      source.claims[0].evidence[0].kind = sample;
      source.claims[0].text = sample === "code" ? "const values = [2, 4, 6];\nvalues[0] === 2;\nvalues[2] === 6;" : "Σᵢ₌₁ⁿ i = n(n + 1)/2\nn ∈ ℕ，n ≥ 1";
    } else if (sample === "unresolved-evidence") {
      relation.evidence_refs = [`evidence:sha256:${"0".repeat(64)}`];
    } else {
      view.relations = [];
      if (sample === "process-fallback") {
        source.label = "資料處理流程";
        source.claims[0].text = "教材提及資料處理流程，但沒有提供各步驟的先後依據。";
        view.status.quality = "needs_review"; view.status.decision = "review";
      }
    }
    source.claims[0].evidence[0].quote = source.claims[0].text;
    const expected = ["general", "process-fallback", "unresolved-evidence"].includes(sample) ? "structure" : sample;
    if (!["structure", "code", "formula"].includes(expected)) {
      const design = sourceDesign(source, [target.label]);
      design.pages[0].takeaway.text = sample === "prerequisite" ? "學習先備" : sample === "contrast" ? "對照：" : "教材關係";
      design.pages[0].blocks[0].relation_ids = [relation.relation_id];
      setDesigns({ [source.concept_id]: design });
    }
    await page.emulateMedia({ reducedMotion: "reduce" });
    for (const width of [1280, 390]) {
      await page.setViewportSize({ width, height: 900 });
      await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
      await showCardBack(page);
      const image = page.locator("canvas.visual-concept-card");
      await showCardBack(page);
      await expect(image).toBeVisible();
      await expect(page.locator(".visual-card svg")).toHaveCount(0);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
      await showCardBack(page);
      const text = await drawnText(page);
      if (sample === "prerequisite") expect(text).toContain("學習先備");
      if (sample === "contrast") expect(text).toContain("對照：");
      if (!["structure", "code", "formula"].includes(expected)) expect(text).toContain(target.label);
      expect(await image.evaluate((canvas: HTMLCanvasElement) => [canvas.width, canvas.height])).toEqual([1200, 760]);
      expect(await page.evaluate(() => window.cardEncodingCount)).toBe(0);
      await showCardBack(page);
    await expectCardTextFits(page);
      // 各圖型以 DOM／來源斷言驗證，不持續累積可重建全頁快照。
      await showCardBack(page);
      await openSources(page);
      await expect(page.locator(".flashcard-point p").first()).toHaveText(source.claims[0].text);
      if (!["structure", "code", "formula"].includes(expected)) {
        await expect(page.getByRole("region", { name: "圖卡關係與來源" }).first()).toContainText(relation.learner_reason);
        const request = page.waitForRequest("**/evidence/*/source");
        await page.getByRole("button", { name: "關係來源 · 第 1 頁", exact: true }).click();
        expect(decodeURIComponent((await request).url())).toContain(relation.evidence_refs[0]);
        await expect(page.getByRole("dialog")).toBeVisible();
        await page.keyboard.press("Escape");
      }
    }
  });
}

test("visual structure read retries the retained revision and ignores completion after navigation", async ({ page }) => {
  await mockCards(page, { saved: true, long: true });
  let failed = true;
  const reads: string[] = [];
  await page.route(`**/v1/card-sets/${cardSetId}/study`, route => {
    reads.push(decodeURIComponent(new URL(route.request().url()).pathname));
    if (failed) return json(route, { schema: "api-error/v1", request_id: sessionId, reason_code: "STORAGE_UNAVAILABLE", retryable: true, message: "Synthetic unavailable structure" }, 503);
    return route.fallback();
  });
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await expect(page.getByRole("heading", { name: "無法開啟卡組" })).toBeVisible();
  await expect(page.locator(".flashcard")).toHaveCount(0);
  failed = false;
  await page.getByRole("button", { name: "重新讀取", exact: true }).click();
  await showCardBack(page);
  await expect(page.locator(".visual-concept-card")).toBeVisible();
  expect(reads.every(url => url.endsWith("/study"))).toBe(true);
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route(`**/v1/card-sets/${cardSetId}/study`, async route => { await gate; await route.fallback(); });
  const pending = page.waitForRequest(`**/v1/card-sets/${cardSetId}/study`);
  await page.reload(); await pending;
  await page.getByRole('navigation', { name: '教材導覽' }).getByRole('link', { name: '翻卡片', exact: true }).click();
  const response = page.waitForResponse(`**/v1/card-sets/${cardSetId}/study`);
  release(); await response;
  await expect(page.locator(".flashcard")).toHaveCount(0);
  await expect(page.locator(".library-item")).toHaveCount(1);
});

test("pending visual structure cannot restore a previous account's card", async ({ page }) => {
  const { view } = await mockCards(page, { saved: true, many: true });
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route(`**/v1/card-sets/${cardSetId}/cards?offset=24&*`, async route => { await gate; await route.fallback(); });
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await showCardBack(page);
  await expect(page.locator('canvas.visual-concept-card')).toBeVisible();
  const pending = page.waitForRequest(`**/v1/card-sets/${cardSetId}/cards?offset=24&*`);
  await showCardList(page);
  await page.getByRole('navigation', { name: '選擇概念卡' }).getByRole('button', { name: view.concepts[30].label, exact: true }).click();
  await pending;
  const aborted = page.waitForEvent("requestfailed", request => request.url().includes("/cards?offset=24"));
  // 另一分頁切換帳號時，立即清除私人內容。
  await page.evaluate(() => { const channel = new BroadcastChannel("studydy-account"); channel.postMessage("identity-changed"); channel.close(); });
  await expect(page.getByRole("heading", { name: "登入你的帳戶" })).toBeVisible();
  await aborted; release();
  await expect(page.locator(".flashcard")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "登入你的帳戶" })).toBeVisible();
});

test("visual labels remain inert text and long excerpts keep full conditions in details", async ({ page }) => {
  const fixture = await mockCards(page, { saved: true, long: true });
  const { view } = fixture;
  view.concepts[0].label = '<script>alert("x")</script> & <image href="https://invalid.test" />';
  const card = view.concepts[0];
  fixture.setDesigns({ [card.concept_id]: sourceDesign(card, ["保留所有必要條件與符號。", "最後一個條件不可遺漏：x != 0。"]) });
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await showCardBack(page);
  expect(await drawnText(page)).toContain("保留所有必要條件與符號。");
  await expect(page.locator(".visual-card script, .visual-card svg")).toHaveCount(0);
  await showCardBack(page);
  await expect(page.locator(".visual-concept-card")).toHaveAttribute("title", view.concepts[0].label + `｜概念卡 · 1/${await page.locator(".visual-concept-card").getAttribute("data-image-count")}`);
  await showCardBack(page);
  await openSources(page);
  await expect(page.locator(".flashcard-point p").first()).toContainText("最後一個條件不可遺漏：x != 0。");
});

for (const sample of visualCases) {
  test(`designed card ${sample}: local text regions, semantic fidelity and mobile display`, async ({ page }) => {
    const { view, setDesigns } = await mockCards(page, { saved: true });
    Object.assign(view, visualCase(sample));
    const card = view.concepts[0];
    if (sample === 'many') {
      const text = card.claims.map(claim => claim.text);
      setDesigns({ [card.concept_id]: sourceDesign(card, [text.slice(0, 4).join("\n"), text.slice(4).join("\n")]) });
    }
    await page.setViewportSize({ width: 1536, height: 960 });
    await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
    await showCardBack(page);
    const image = page.locator("canvas.visual-concept-card");
    await showCardBack(page);
    await showCardBack(page);
    await expectCardTextFits(page);
    if (sample === 'two') expect((await cardDrawing(page)).iconStrokes).toBeGreaterThan(0);
    if (sample === 'many') {
      await showCardBack(page);
      await expect(image).toHaveAttribute('data-image-count', '2');
      await page.getByRole('button', { name: '下一張', exact: true }).click();
      await showCardBack(page);
      await expect(image).toHaveAttribute('data-image-index', '2');
      await showCardBack(page);
      for (const claim of view.concepts[0].claims.slice(4)) expect(await drawnText(page)).toContain(claim.text);
    }
    if (sample === 'code' || sample === 'formula') {
      const original = card.claims[0].text.split("\n").map(line => line.trim()).filter(Boolean);
      const text = (await drawnText(page)).replace(/\s/g, '');
      for (const line of original) expect(text).toContain(line.replace(/\s/g, ''));
    }
    const counterBeforeResize = await page.locator('.card-dock-count').innerText();
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(page.locator('.card-dock-count')).toHaveText(counterBeforeResize);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    await showCardBack(page);
    await openSources(page);
    expect(await page.locator('.flashcard-point p').allTextContents()).toEqual(view.concepts[0].claims.map(c => c.text));
    if (sample === 'missing-relation') await expect(page.getByRole('region', { name: '待複核的教材關係' })).toContainText(view.relations[0].learner_reason);
  });
}

test('relation details keep all original reasons and sources', async ({ page }) => {
  const fixture = await mockCards(page, { saved: true });
  const { view } = fixture;
  const original = view.relations[0];
  view.relations.push({ ...original, relation_id: `relation:sha256:${'9'.repeat(64)}`, type: 'part_of', learner_reason: '合成案例：A 是 B 的組成部分。' });
  const card = view.concepts[0];
  const design = sourceDesign(card, [`整體：${view.concepts[1].label}\n組成部分：${card.label}`]);
  design.pages[0].blocks[0].relation_ids = view.relations.map(relation => relation.relation_id);
  fixture.setDesigns({ [card.concept_id]: design });
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await showCardBack(page);
  const text = await drawnText(page);
  expect(text).toContain("整體");
  expect(text).toContain("組成部分");
  expect(text).toContain(view.concepts[0].label);
  expect(text).toContain(view.concepts[1].label);
  await showCardBack(page);
  await openSources(page);
  const relations = page.getByRole('region', { name: '圖卡關係與來源' });
  await expect(relations).toHaveCount(2);
  await expect(relations.nth(0)).toContainText(view.relations[1].learner_reason);
  await expect(relations.nth(1)).toContainText(original.learner_reason);
  const request = page.waitForRequest('**/evidence/*/source');
  await relations.nth(1).getByRole('button').first().click();
  expect(decodeURIComponent((await request).url())).toContain(original.evidence_refs[0]);
});

test('designed prose preserves paragraph gaps and avoids orphan Chinese punctuation', async ({ page }) => {
  const { view } = await mockCards(page, { saved: true });
  view.relations = [];
  view.concepts[0].label = '段落閱讀';
  view.concepts[0].claims[0].text = '這是第一段。\n\n第二段保留空白分隔。';
  view.concepts[0].claims[0].evidence[0].quote = view.concepts[0].claims[0].text;
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await showCardBack(page);
  const lines = (await cardDrawing(page)).texts.filter(line => ['這是第一段。', '', '第二段保留空白分隔。'].includes(line.text));
  expect(lines.map(l => l.text)).toEqual(['這是第一段。', '', '第二段保留空白分隔。']);
  expect(lines[1].y - lines[0].y).toBeGreaterThan(0);
  expect(lines[2].y - lines[0].y).toBeCloseTo(2 * (lines[1].y - lines[0].y), 2);
});

test("an unavailable icon bundle leaves the original card content accessible", async ({ page }) => {
  await mockCards(page, { saved: true });
  await page.route('**/assets/ConceptCardArtwork-*.js', route => route.abort());
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await showCardBack(page);
  await expect(page.getByRole('status')).toContainText('圖卡載入失敗');
  await openSources(page);
  await expect(page.getByRole('button', { name: '下載 PNG' })).toBeDisabled();
  await showCardBack(page);
  await openSources(page);
  await expect(page.locator('.flashcard-point p').first()).toContainText('堆疊');
});

test("relation artwork shows three source claims beside the diagram without an omitted notice", async ({ page }) => {
  const { view } = await mockCards(page, { saved: true });
  const concept = view.concepts[0];
  concept.claims.push(...[7,8].map(n => ({ ...structuredClone(concept.claims[0]), claim_id: `claim:sha256:${String(n).repeat(64)}`, text: `教材重點 ${n}：保留原文的條件與來源。` })));
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await showCardBack(page);
  await showCardBack(page);
  const text = await drawnText(page);
  for (const claim of concept.claims) expect(text).toContain(claim.text);
  expect(text).not.toContain("另有");
  await expectCardTextFits(page);
});

test("short and detailed cards keep a fixed canvas and navigation position", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1050 });
  const fixture = await mockCards(page, { saved: true });
  const { view } = fixture;
  const relations = view.relations;
  const concept = view.concepts[0]; concept.label = "概念";
  concept.claims = [concept.claims[0]];
  concept.claims[0].text = "這是一則簡短的教材重點。";
  concept.claims[0].evidence[0].quote = concept.claims[0].text;
  view.relations = [];
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await showCardBack(page);
  const image = page.locator("canvas.visual-concept-card");
  await showCardBack(page);
  await expect(page.locator("canvas.visual-concept-card")).toBeVisible();
  expect(Number(await image.getAttribute('height'))).toBe(760);
  const before = await page.getByRole("button", { name: "下一張", exact: true }).boundingBox();
  await showCardBack(page);
  expect(await drawnText(page)).not.toContain("原文節錄");
  await showCardBack(page);
  expect(await drawnText(page)).toContain(concept.claims[0].text);
  view.relations = relations;
  fixture.setDesigns({ [concept.concept_id]: sourceDesign(concept, [`${concept.claims[0].text}\n${view.concepts[1].label}`]) });
  await page.reload();
  await showCardBack(page);
  expect(Number(await image.getAttribute('height'))).toBe(760);
  const after = await page.getByRole("button", { name: "下一張", exact: true }).boundingBox();
  expect(after).toEqual(before);
  await page.getByRole("button", { name: "下一張", exact: true }).click();
  await expect(page.locator(".card-dock-count")).toContainText("2 / 2");
  await showCardBack(page);
  expect(await page.getByRole("button", { name: "完成本輪", exact: true }).boundingBox()).toEqual(before);
  await showCardBack(page);
  expect(await drawnText(page)).not.toContain("原文節錄");
  expect(Number(await image.getAttribute('height'))).toBe(760);
});

for (const scenario of [
  { label: "格式示例", kind: "table", lines: ["Input: abc", "Count: 3", "Result: xyz"], check: "xyz" },
  { label: "回應分類", kind: "classification", lines: ["來源中的分類", "2xx", "完成", "5xx", "需要確認原因"], check: "5xx" },
  { label: "訊息分區", kind: "fields", lines: ["訊息分區", "控制資訊  |  內容資料"], check: "內容資料" },
  { label: "交換步驟", kind: "sequence", lines: ["依來源順序交换。", "1 甲端 → 乙端", "START", "17", "2 乙端 → 甲端", "READY", "18", "不增加其他步驟。"], check: "READY" },
]) test(`source structure ${scenario.label} is preserved on a designed card`, async ({ page }) => {
  const fixture = await mockCards(page, { saved: true });
  const { view } = fixture;
  view.relations = [];
  const card = view.concepts[0], claim = card.claims[0], template = structuredClone(claim.evidence[0]);
  card.label = scenario.label;
  claim.text = scenario.lines.join(" ");
  claim.evidence = scenario.lines.map((quote, index) => ({ ...structuredClone(template), evidence_id: `evidence:sha256:${(index + 100).toString(16).padStart(64, "0")}`, quote, kind: "paragraph" }));
  const text = scenario.kind === "sequence"
    ? [scenario.lines[0], scenario.lines.slice(1, 4).join(" "), scenario.lines.slice(4, 7).join(" "), scenario.lines[7]].join("\n")
    : scenario.kind === "classification"
      ? [scenario.lines[0], scenario.lines.slice(1, 3).join(" "), scenario.lines.slice(3).join(" ")].join("\n")
      : scenario.lines.join("\n");
  fixture.setDesigns({ [card.concept_id]: sourceDesign(card, [text]) });
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await showCardBack(page);
  const image = page.locator("canvas.visual-concept-card");
  await showCardBack(page);
  await showCardBack(page);
  expect(await drawnText(page)).toContain(scenario.check);
  await showCardBack(page);
  expect(await drawnText(page)).not.toContain("原文節錄");
  await showCardBack(page);
  await expect(image).toHaveAttribute('height', '760');
  if (scenario.kind === 'sequence') {
    await showCardBack(page);
    const text = await drawnText(page);
    expect(text.indexOf('START')).toBeLessThan(text.indexOf('READY'));
    expect(text).toContain("甲端"); expect(text).toContain("乙端");
  }
  await expectCardTextFits(page);
  await showCardBack(page);
  await openSources(page);
  await expect(page.locator('.flashcard-point p').first()).toContainText(scenario.lines[0]);
});

test("concept canvases share the deck navigation, counter and export", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1050 });
  const fixture = await mockCards(page, { saved: true });
  const { view } = fixture;
  view.relations = [];
  const concept = view.concepts[0];
  concept.claims = Array.from({ length: 7 }, (_, i) => ({ ...structuredClone(concept.claims[0]), claim_id: `claim:sha256:${(i + 100).toString(16).padStart(64, "0")}`, text: `這是教材的第 ${i + 1} 則重點。` }));
  const texts = concept.claims.map(claim => claim.text);
  fixture.setDesigns({ [concept.concept_id]: sourceDesign(concept, [texts.slice(0, 4).join("\n"), texts.slice(4).join("\n")]) });
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await showCardBack(page);
  const image = page.locator("canvas.visual-concept-card");
  await showCardBack(page);
  await expect(image).toHaveAttribute('data-image-count', '2');
  await showCardBack(page);
  expect(await drawnText(page)).not.toContain("原文節錄");
  await expect(page.locator('.card-dock-count')).toContainText('1 / 3');
  const bounds = await page.locator("canvas.visual-concept-card").boundingBox();
  await page.getByRole('button', { name: '下一張', exact: true }).click();
  await showCardBack(page);
  await expect(image).toHaveAttribute('data-image-index', '2');
  expect(await page.locator("canvas.visual-concept-card").boundingBox()).toEqual(bounds);
  await showCardBack(page);
  expect(await drawnText(page)).toContain(concept.claims[6].text);
  await showCardBack(page);
  expect(await drawnText(page)).not.toContain("另有");
  const downloading = page.waitForEvent('download');
  await openSources(page);
  await page.getByRole('button', { name: '下載 PNG', exact: true }).click();
  expect((await downloading).suggestedFilename()).toMatch(/-2\.png$/);
  await page.getByRole('button', { name: '下一張', exact: true }).click();
  await showCardBack(page);
  await expect(image).toHaveAttribute('data-image-index', '1');
  await expect(page.locator('.card-dock-count')).toContainText('3 / 3');
  await page.keyboard.press('ArrowLeft');
  await showCardBack(page);
  await expect(image).toHaveAttribute('data-image-index', '2');
  await expect(page.locator('.card-dock-count')).toContainText('2 / 3');
  await page.keyboard.press('ArrowRight');
  await page.getByRole('button', { name: '完成本輪', exact: true }).click();
  await expect(page.getByRole('heading', { name: '已瀏覽全部卡片' })).toBeVisible();
  await page.getByRole('button', { name: '再看一次', exact: true }).click();
  await showCardBack(page);
  await expect(image).toHaveAttribute('data-image-index', '1');
});

test("a long paragraph continues until its final condition is visible", async ({ page }) => {
  const fixture = await mockCards(page, { saved: true, long: true });
  const { view } = fixture;
  view.relations = [];
  const claim = view.concepts[0].claims[0];
  claim.evidence[0].quote = claim.text;
  const card = view.concepts[0];
  const chars = Array.from(claim.text);
  const pageLength = Math.ceil(chars.length / 3);
  const bodies = [0, 1, 2].map(index => chars.slice(index * pageLength, (index + 1) * pageLength).join(""));
  fixture.setDesigns({ [card.concept_id]: sourceDesign(card, bodies) });
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await showCardBack(page);
  const image = page.locator("canvas.visual-concept-card");
  await showCardBack(page);
  await expect(image).toHaveAttribute('data-image-index', '1');
  const count = Number(await image.getAttribute('data-image-count'));
  expect(count).toBe(bodies.length);
  let text = '';
  for (let i = 0; i < count; i++) {
    await showCardBack(page);
    expect(await drawnText(page)).not.toContain("原文節錄");
    text += (await cardDrawing(page)).texts.filter(line => !["核對教材重點。", "教材內容", card.label].includes(line.text) && !/^第 .* 張圖$/.test(line.text)).map(line => line.text).join('');
    if (i < count - 1) { await page.getByRole('button', { name: '下一張', exact: true }).click(); await showCardBack(page); }
  }
  expect(text.replace(/\s/g, '')).toBe(claim.text.replace(/\s/g, ''));
});

test("canvas preview encodes only on download and has no zoom", async ({ page }) => {
  await mockCards(page, { saved: true });
  await page.goto(`/concept-cards/${cardSetId}`);
  const preview = page.locator(".visual-card > canvas.visual-concept-card");
  await showCardBack(page);
  await expect(preview).toBeVisible();
  expect(await page.evaluate(() => window.cardEncodingCount)).toBe(0);
  const downloaded = page.waitForEvent("download");
  await openSources(page);
  await page.getByRole("button", { name: "下載 PNG", exact: true }).click();
  const stream = (await (await downloaded).createReadStream())!;
  const chunks = [];
  for await (const chunk of stream) chunks.push(chunk);
  const png = Buffer.concat(chunks);
  expect([...png.subarray(0, 8)]).toEqual([137, 80, 78, 71, 13, 10, 26, 10]);
  expect(await page.evaluate(() => window.cardEncodingCount)).toBe(1);
  await page.getByRole("button", { name: "下一張", exact: true }).click();
  await showCardBack(page);
  await expect(preview).toHaveAttribute("aria-label", "陣列（Array）視覺化概念卡");
  expect(await page.evaluate(() => window.cardEncodingCount)).toBe(1);
});

test("returning to a card and reopening the deck reuse bounded canvas memory", async ({ page }) => {
  await mockCards(page, { saved: true });
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await showCardBack(page);
  const image = page.locator("canvas.visual-concept-card");
  await showCardBack(page);
  await expect(image).toBeVisible();
  await page.getByRole("button", { name: "下一張", exact: true }).click();
  await showCardBack(page);
  await expect(image).toHaveAttribute("aria-label", "陣列（Array）視覺化概念卡");
  await showCardBack(page);
  await expect(image).toBeVisible();
  expect(await page.evaluate(() => window.cardEncodingCount)).toBe(0);
  await page.evaluate(() => {
    HTMLCanvasElement.prototype.toBlob = () => { throw new Error("UNEXPECTED_REENCODE"); };
    CanvasRenderingContext2D.prototype.fillText = () => { throw new Error("UNEXPECTED_REDRAW"); };
  });
  await page.getByRole("button", { name: "上一張", exact: true }).click();
  await showCardBack(page);
  await expect(image).toHaveAttribute("aria-label", "堆疊（Stack）視覺化概念卡");
  await showCardBack(page);
  await expect(image).toBeVisible();
  await page.getByRole('navigation', { name: '教材導覽' }).getByRole('link', { name: '翻卡片', exact: true }).click();
  await page.getByRole('button', { name: '開始翻卡', exact: true }).click();
  await showCardBack(page);
  await expect(image).toBeVisible();
  await showCardBack(page);
  await expect(image).toHaveAttribute("aria-label", "堆疊（Stack）視覺化概念卡");
  expect(await page.evaluate(() => window.cardEncodingCount)).toBe(0);
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("canvas cache evicts old pages instead of keeping every image", async ({ page }) => {
  const { view } = await mockCards(page, { saved: true, many: true });
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  const canvas = page.locator('canvas.visual-concept-card');
  await showCardBack(page);
  await expect(canvas).toBeVisible();
  for (let index = 1; index < 11; index++) {
    await page.getByRole('button', { name: '下一張', exact: true }).click();
    await showCardBack(page);
    await expect(canvas).toHaveAttribute('aria-label', `${view.concepts[index].label}視覺化概念卡`);
    await showCardBack(page);
    await expect(canvas).toBeVisible();
  }
  const before = await page.evaluate(() => window.cardRenderCount);
  await showCardList(page);
  await page.getByRole('navigation', { name: '選擇概念卡' }).getByRole('button', { name: '堆疊（Stack）', exact: true }).click();
  await showCardBack(page);
  await expect(canvas).toHaveAttribute('aria-label', '堆疊（Stack）視覺化概念卡');
  await showCardBack(page);
  await expect(canvas).toBeVisible();
  expect(await page.evaluate(() => window.cardRenderCount)).toBeGreaterThan(before);
  expect(await page.evaluate(() => window.cardEncodingCount)).toBe(0);
});

test("a failed canvas drawing leaves sources available and can be retried", async ({ page }) => {
  await mockCards(page, { saved: true });
  await page.addInitScript(() => {
    const drawImage = CanvasRenderingContext2D.prototype.drawImage;
    CanvasRenderingContext2D.prototype.drawImage = function (...args: unknown[]) {
      if (this.canvas.classList.contains("visual-concept-card")) {
        CanvasRenderingContext2D.prototype.drawImage = drawImage;
        throw new Error("synthetic drawing failure");
      }
      Reflect.apply(drawImage, this, args);
    };
  });
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await showCardBack(page);
  await expect(page.getByRole('alert')).toHaveText('圖卡繪製失敗，請再試一次。');
  await showCardBack(page);
  await openSources(page);
  await expect(page.locator('.flashcard-point p').first()).toContainText('堆疊');
  await page.getByRole('region', { name: '完整重點與來源' }).getByRole('button', { name: '關閉' }).click();
  await page.getByRole('button', { name: '重試圖卡', exact: true }).click();
  await showCardBack(page);
  await expect(page.locator('canvas.visual-concept-card')).toBeVisible();
  await expect(page.getByRole('alert')).toHaveCount(0);
});

function designedCard(view: ReturnType<typeof structureView>, layout: 'focus' | 'compare' | 'flow' | 'grid', count: number): CardDesign {
  const card = view.concepts[0];
  const sources = { claim_ids: card.claims.map(c => c.claim_id), relation_ids: [], evidence_ids: [...new Set(card.claims.flatMap(c => c.evidence.map(e => e.evidence_id)))] };
  return { schema: 'concept-card-design/v1', revision: 'card-design:sha256:' + 'a'.repeat(64), provider: { model_id: 'synthetic', revision: 'test', api_protocol: 'test' }, details_claim_ids: [],
    pages: [{ title: '記住核心機制', layout, takeaway: { text: '先確認必要條件，再判斷操作結果。', ...sources },
      blocks: Array.from({ length: count }, (_, i) => ({ heading: ['必要前提', '處理方式', '回覆結果', '下一步'][i], text: layout === 'grid' && count === 4 ? '確認條件與對應結果。' : '保留必要的條件，省去重複鋪陳。', icon: ['list-check', 'cpu', 'database', 'clock'][i], ...sources })),
      links: layout === 'flow' ? Array.from({ length: count - 1 }, (_, i) => ({ source: i, target: i + 1, label: '成立後', ...sources })) : [] }] };
}

for (const [layout, count] of [['focus', 1], ['focus', 2], ['compare', 2], ['flow', 2], ['flow', 3], ['flow', 4], ['grid', 3], ['grid', 4]] as const) {
  test(`model-designed ${layout}/${count} keeps readable blocks and exact source access`, async ({ page }) => {
    const fixture = await mockCards(page, { saved: true, long: true });
    const design = designedCard(fixture.view, layout, count);
    fixture.setDesigns({ [fixture.view.concepts[0].concept_id]: design });
    await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
    await showCardBack(page);
    await expect(page.locator('canvas.visual-concept-card')).toHaveAttribute('data-layout', 'designed');
    await showCardBack(page);
    await expectCardTextFits(page);
    await showCardBack(page);
    expect(await drawnText(page)).toContain(design.pages[0].takeaway.text);
    await showCardBack(page);
    expect(await drawnText(page)).not.toContain('最後一個條件不可遺漏');
    await showCardBack(page);
    await openSources(page);
    await expect(page.getByRole('button', { name: '本張引用 · 第 1 頁', exact: true })).toBeVisible();
    await expect(page.locator('.flashcard-point p').first()).toContainText('最後一個條件不可遺漏');
    expect(await page.evaluate(() => window.cardEncodingCount)).toBe(0);
    const downloading = page.waitForEvent('download');
    await openSources(page);
    await page.getByRole('button', { name: '下載 PNG', exact: true }).click();
    expect((await downloading).suggestedFilename()).toMatch(/\.png$/);
  });
}

for (const [layout, count] of [['focus', 1], ['compare', 2], ['grid', 4], ['flow', 4]] as const) {
  test(`model-designed ${layout} wraps long text without truncation or fixed-height rejection`, async ({ page }) => {
    await page.setViewportSize({width:1440,height:900});
    const fixture = await mockCards(page, { saved: true });
    const design = designedCard(fixture.view, layout, count);
    design.pages[0].title = '長標題依照實際字型量測換行並保留完整內容'.repeat(3);
    design.pages[0].takeaway.text = '結論需要完整保留必要條件，卡面應隨文字內容增高。'.repeat(5);
    for (const block of design.pages[0].blocks) {
      block.heading = '較長的區塊標題也必須完整換行顯示';
      block.text = '這段內容超過原本估算的字寬限制，但只需要正常換行即可完整閱讀。'.repeat(5);
    }
    fixture.setDesigns({ [fixture.view.concepts[0].concept_id]: design });
    await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
    await showCardBack(page);
    await expectCardTextFits(page);
    const text = await drawnText(page);
    expect(text).toContain(design.pages[0].title);
    expect(text).toContain(design.pages[0].takeaway.text);
    expect(text).toContain(design.pages[0].blocks[0].text);
    expect(await page.locator('canvas.visual-concept-card').evaluate((canvas: HTMLCanvasElement) => canvas.height)).toBeGreaterThan(760);
    const reading = page.locator('.visual-card');
    for (const bottom of [false, true]) {
      if (bottom) await reading.evaluate(element => { element.scrollTop = element.scrollHeight; });
      const size = await reading.evaluate(element => ({overflow:element.scrollWidth > element.clientWidth,scrollable:element.scrollHeight > element.clientHeight}));
      expect(size.overflow).toBe(false);
      for (const name of ['上一張','下一張']) {
        const bounds = (await page.getByRole('button',{name,exact:true}).boundingBox())!;
        expect(bounds.y).toBeGreaterThanOrEqual(0);
        expect(bounds.y + bounds.height).toBeLessThanOrEqual(page.viewportSize()!.height);
      }
    }
    await openSources(page);
    const download = page.getByRole('button', { name: '下載 PNG', exact: true });
    await expect(download).toBeEnabled();
    const downloading = page.waitForEvent('download');
    await download.click();
    expect(await (await downloading).failure()).toBeNull();
  });
}

test("a wide formula in a designed block preserves the formula and the following text", async ({page},testInfo) => {
  const fixture=await mockCards(page,{saved:true,savedCount:1});
  const design=designedCard(fixture.view,'flow',4);
  design.pages[0].blocks[0].text=String.raw`前文 $\frac{abcdefghijklmno}{pqrstuvwxyz}$ 與 $$`+Array.from({length:24},(_,i)=>`a_{${i}}`).join(" + ")+"$$ 後文必須保留";
  fixture.setDesigns({[fixture.view.concepts[0].concept_id]:design});
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await showCardBack(page);
  const canvas=page.locator('canvas.visual-concept-card');await expect(canvas).toBeVisible();
  await showCardBack(page);
  expect(await drawnText(page)).toContain('後文必須保留');
  await openSources(page);
  const downloading=page.waitForEvent('download');await page.getByRole('button',{name:'下載 PNG',exact:true}).click();
  await (await downloading).saveAs(testInfo.outputPath('wide-formula-card.png'));
});

test("comparison front reveals its headings before the full saved design", async ({ page }) => {
  const fixture = await mockCards(page, { saved: true });
  const design = designedCard(fixture.view, "compare", 2);
  fixture.setDesigns({ [fixture.view.concepts[0].concept_id]: design });
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await expect(page.locator(".card-practice-comparison strong")).toHaveText(design.pages[0].blocks.map(block => block.heading));
  await showCardBack(page);
  await expect(page.locator("canvas.visual-concept-card")).toBeVisible();
});

for (const viewport of [{ width: 1536, height: 730 }]) {
  test(`${viewport.width}x${viewport.height}: a short card shows whole without scrolling the page or the card`, async ({ page }) => {
    await page.setViewportSize(viewport);
    await mockCards(page, { saved: true });
    await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
    await showCardBack(page);
    const canvas = page.locator(".visual-concept-card");
    await expect(canvas).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollHeight <= window.innerHeight)).toBe(true);
    const reader = page.locator(".visual-card");
    expect(await reader.evaluate(element => element.scrollHeight - element.clientHeight)).toBeLessThanOrEqual(1);
    await expect(page.locator(".visual-card-more")).toHaveCount(0);
    const box = (await canvas.boundingBox())!, dock = (await page.locator(".card-dock").boundingBox())!;
    expect(box.y + box.height).toBeLessThanOrEqual(dock.y);
    expect(dock.y + dock.height).toBeLessThanOrEqual(viewport.height);
    expect(box.width).toBeLessThanOrEqual(1000);
  });
}

test("a long card stops at the minimum scale and scrolls inside the card", async ({ page }) => {
  await page.setViewportSize({ width: 1536, height: 730 });
  const fixture = await mockCards(page, { saved: true });
  const design = designedCard(fixture.view, "grid", 4);
  design.pages[0].takeaway.text = "結論需要完整保留必要條件，卡面應隨文字內容增高。".repeat(12);
  for (const block of design.pages[0].blocks) block.text = "這段內容超過原本估算的字寬限制，但只需要正常換行即可完整閱讀。".repeat(14);
  fixture.setDesigns({ [fixture.view.concepts[0].concept_id]: design });
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await showCardBack(page);
  const canvas = page.locator(".visual-concept-card");
  await expect(canvas).toBeVisible();
  const height = Number(await canvas.getAttribute("height"));
  expect(height).toBeGreaterThan(2000);
  // 下限：內文 36 × 1.2 的字體縮放後約 16px，即 0.37 倍。
  expect((await canvas.boundingBox())!.width / 1200).toBeCloseTo(0.37, 2);
  const reader = page.locator(".visual-card");
  await expect(reader).toHaveClass(/is-scrollable/);
  await expect(page.locator(".visual-card-more")).toBeVisible();
  await reader.evaluate(element => { element.scrollTop = element.scrollHeight; });
  await expect(page.locator(".visual-card-more")).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollHeight <= window.innerHeight)).toBe(true);
});
