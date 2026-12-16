/**
 * 驗證已儲存概念卡的瀏覽與複習流程。
 *
 * 涵蓋情境：翻面與跨批次換卡、來源查閱、帳號切換後的資料隔離、熟悉度標記與加強複習。
 * 測試環境：以 card-mocks.ts 模擬卡組 API，並以 material-rail 測試輔助檔檢查教材側欄的小幫手入口。
 */

import { expectChatInMaterialRail } from "../../fixtures/material-rail";
import { expect, test, type Page } from "@playwright/test";
import { artifactId, materialId, runId, sessionId, structureRevision, structureView, json } from "../../fixtures/knowledge-map";
import { cardSetId, mapPath, showCardBack, openSources, showCardList, sourceDesign, mockCards } from "./card-mocks";

test("mobile keeps review status, long content and sources usable without page overflow", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockCards(page, { saved: true, long: true });
  await page.goto(`/concept-cards/${cardSetId}`);
  await expect(page.getByRole("button", { name: "舊版內容 · 更新此卡組" })).toBeVisible();
  await showCardBack(page);
  // 圖卡模組載入後抽屜會換成另一個節點（VisualConceptCard 的載入前後分支）；先等圖卡畫好，量到的才是最後留在畫面上的抽屜。
  await expect(page.locator("canvas.visual-concept-card")).toBeVisible();
  await openSources(page);
  await expect(page.locator(".flashcard-content")).toContainText("x != 0");
  await expect(page.getByText("教材版本待複核", { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "概念重點來源", exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  const content = page.locator(".card-source-drawer");
  expect(await content.evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(true);
  await content.evaluate((element) => { element.scrollTop = element.scrollHeight; });
  await expect(page.getByText(/來源狀態/)).toHaveCount(0);
  await page.getByRole("button", { name: "Synthetic.pdf · 第 1 頁" }).click();
  await expect(page.getByRole("dialog", { name: "教材來源" })).toBeInViewport();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "下一張", exact: true }).click();
  await showCardBack(page);
  await openSources(page);
  await page.screenshot({ path: "../.studydy-runtime/card-preview/study-mobile.png", fullPage: true });
});

test("library stays aligned and card review keeps compact content and controls", async ({ page }) => {
  await page.setViewportSize({ width: 1536, height: 960 });
  await mockCards(page, { saved: true });
  await page.goto("/materials");
  const materialCard = (await page.locator('.library-item').first().boundingBox())!;
  await page.getByRole('navigation', { name: '主要導覽' }).getByRole('link', { name: /^翻卡片/ }).click();
  const cardTile = (await page.locator('.library-item').first().boundingBox())!;
  // 三個清單頁共用同一套欄數：卡組卡片與教材卡片左緣與寬度一致。
  expect(cardTile.x).toBeCloseTo(materialCard.x, 0);
  expect(Math.abs(cardTile.width - materialCard.width)).toBeLessThanOrEqual(1);
  // 卡組加上封面插畫後仍維持單張卡片高度上限。
  expect(cardTile.height).toBeLessThan(420);
  await expect(page.getByRole('heading', { name: '翻卡片', exact: true, level: 1 })).toHaveCount(1);
  await expect(page.locator('.library-item').getByRole('button', { name: '調整卡組', exact: true })).toHaveCount(0);
  await page.screenshot({ path: "../.studydy-runtime/card-preview/library-aligned.png", fullPage: true });
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  await page.route(`**/v1/card-sets/${cardSetId}/study`, async route => { await held; await route.fallback(); });
  await page.getByRole("button", { name: "開始翻卡", exact: true }).click();
  const back = page.getByRole('button', {name:'回到翻卡片', exact:true});
  await expect(back).toBeVisible();
  const loadingBack = (await back.boundingBox())!;
  // 返回鍵在教材側欄右邊的內容區，讀取前後位置不變。
  const rail = (await page.locator('.material-rail').boundingBox())!;
  expect(loadingBack.x).toBeGreaterThanOrEqual(rail.x + rail.width);
  release();
  await showCardBack(page);
  await expect(page.locator(".visual-concept-card")).toBeVisible();
  expect((await back.boundingBox())!.x).toBeCloseTo(loadingBack.x, 0);
  expect((await back.boundingBox())!.y).toBeCloseTo(loadingBack.y, 0);
  const shell = (await page.locator(".card-shell").boundingBox())!;
  const canvas = (await page.locator(".visual-concept-card").boundingBox())!;
  expect(canvas.width / canvas.height).toBeCloseTo(1200 / Number(await page.locator(".visual-concept-card").getAttribute("height")), 1);
  expect(canvas.width).toBeLessThanOrEqual(1000);
  expect(shell.width).toBeLessThanOrEqual(1040);
  // 上一張／下一張在卡片左右兩側的空白處，不佔卡片下方的高度。
  const previous = (await page.getByRole('button', {name:'上一張', exact:true}).boundingBox())!;
  const next = (await page.getByRole('button', {name:'下一張', exact:true}).boundingBox())!;
  expect(previous.x + previous.width).toBeLessThanOrEqual(shell.x);
  expect(next.x).toBeGreaterThanOrEqual(shell.x + shell.width);
  expect(previous.width).toBeCloseTo(54, 0);
  const controls = page.locator('.card-dock');
  await expect(controls).toContainText('1 / 2');
  const header = page.locator('.cards-study-heading');
  for (const name of ['洗牌重看', '下載整組卡片']) await expect(header.getByRole('button', {name, exact: true})).toBeVisible();
  await page.setViewportSize({width:390,height:844});
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  // 手機：圓鈕在卡片下方左右，操作列不浮動。
  const mobileShell = (await page.locator('.card-shell').boundingBox())!;
  const mobilePrev = (await page.getByRole('button', {name:'上一張', exact:true}).boundingBox())!;
  const mobileNext = (await page.getByRole('button', {name:'下一張', exact:true}).boundingBox())!;
  expect(mobilePrev.y).toBeGreaterThanOrEqual(mobileShell.y + mobileShell.height);
  expect(mobileNext.x).toBeGreaterThan(mobilePrev.x + mobilePrev.width);
  await expect(controls).toHaveCSS('position', 'static');
  await page.setViewportSize({width:1536,height:960});
  await page.screenshot({ path: "../.studydy-runtime/card-preview/study-wide.png", fullPage: true });
});

test("desktop code scroll preserves keyboard control and formula literals", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { view } = await mockCards(page, { saved: true });
  const claim = view.concepts[0].claims[0];
  claim.text = "def compare(values):\n    return " + "values[index] != 0 and ".repeat(30) + "values[-1] <= 100\n# 最後一行不可遺漏";
  claim.evidence[0].kind = "code";
  claim.evidence[0].quote = claim.text;
  const formula = "f(x) = (x² − 1)/(x − 1), x ≠ 1\nΣᵢ₌₁ⁿ i = n(n + 1)/2；n ∈ ℕ，n ≥ 1\nP(A | B) = P(A ∩ B)/P(B)，P(B) > 0";
  view.concepts[1].claims[0].text = formula;
  await page.goto(`/concept-cards/${cardSetId}`);
  await showCardBack(page);
  // 圖卡模組載入後抽屜會換成另一個節點（VisualConceptCard 的載入前後分支）；先等圖卡畫好，量到的才是最後留在畫面上的抽屜。
  await expect(page.locator("canvas.visual-concept-card")).toBeVisible();
  await openSources(page);
  const code = page.locator(".flashcard-point .is-code");
  expect(await code.textContent()).toBe(claim.text);
  expect(await code.evaluate((e) => e.scrollWidth > e.clientWidth)).toBe(true);
  await code.focus();
  await page.keyboard.press("ArrowRight");
  await expect.poll(() => code.evaluate((e) => e.scrollLeft)).toBeGreaterThan(0);
  await expect(page.locator(".card-dock-count")).toContainText("1 / 2");
  await code.evaluate((e) => { e.scrollLeft = e.scrollWidth; });
  expect(await code.evaluate((e) => Math.abs(e.scrollWidth - e.clientWidth - e.scrollLeft) < 2)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.getByRole("button", { name: "下一張", exact: true }).click();
  await showCardBack(page);
  await openSources(page);
  expect(await page.locator(".flashcard-point p").textContent()).toBe(formula);
});

test("card sources keep distinct files on the same page and recover after source failure", async ({ page }) => {
  const { view } = await mockCards(page, { saved: true });
  const claim = view.concepts[0].claims[0];
  const first = claim.evidence[0];
  Object.assign(first, { source_id: materialId, source_name: "A.pdf", normalized_page: 1 });
  const second = { ...first, evidence_id: `evidence:sha256:${"9".repeat(64)}`, source_id: runId, source_name: "B.pdf", page: 2, normalized_page: 1 };
  claim.evidence.push(second);
  view.concepts[0].claims.push({ ...claim, claim_id: `claim:sha256:${"8".repeat(64)}`, evidence: [first] });
  const secondArtifact = "66666666-6666-4666-8666-666666666666";
  const reads: string[] = [];
  let failed = true;
  await page.route("**/evidence/*/source", (route) => {
    reads.push(decodeURIComponent(new URL(route.request().url()).pathname));
    const evidence = reads.at(-1)!.includes(second.evidence_id) ? second : first;
    if (evidence === second && failed) return json(route, { schema: "api-error/v1", request_id: sessionId, reason_code: "RESOURCE_NOT_FOUND", retryable: false, message: "Synthetic missing source" }, 404);
    const artifact = evidence === first ? artifactId : secondArtifact;
    return json(route, { schema: "evidence-source/v1", format: "pdf", display_name: evidence === first ? "A.pdf" : "B.pdf", original_name: evidence === first ? "A.pdf" : "B.pdf", original_url: `/v1/artifacts/${artifact}/download`, preview_url: `/v1/artifacts/${artifact}#page=1`, normalized_page: 1, accuracy: "exact", origin_locators: [], label: "PDF 第 1 頁" });
  });
  await page.goto(`/concept-cards/${cardSetId}`);
  await showCardBack(page);
  await openSources(page);
  const links = page.getByRole("region", { name: "概念重點來源", exact: true }).getByRole("button");
  await expect(links).toHaveCount(2);
  const positions = await links.evaluateAll(elements => elements.map(element => element.getBoundingClientRect().y));
  expect(Math.abs(positions[0] - positions[1])).toBeLessThanOrEqual(1);
  await page.getByRole("button", { name: "A.pdf · 第 1 頁", exact: true }).click();
  await expect(page.getByRole("link", { name: "開啟 PDF 來源頁" })).toHaveAttribute("href", `/v1/artifacts/${artifactId}#page=1`);
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "B.pdf · 第 1 頁", exact: true }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  failed = false;
  await page.getByRole("button", { name: "B.pdf · 第 1 頁", exact: true }).click();
  await expect(page.getByRole("link", { name: "開啟 PDF 來源頁" })).toHaveAttribute("href", `/v1/artifacts/${secondArtifact}#page=1`);
  expect(reads).toEqual([first, second, second].map((e) => `${decodeURIComponent(view.source_resolver)}/${e.evidence_id}/source`));
});

test("switching account while a card read is pending hides old content and rejects its URL", async ({ page }) => {
  await mockCards(page, { saved: true });
  let release!: () => void;
  const gate = new Promise<void>((resolve) => { release = resolve; });
  await page.route(`**/v1/card-sets/${cardSetId}/study`, async (route) => { await gate; await route.fallback(); });
  const pending = page.waitForRequest(`**/v1/card-sets/${cardSetId}/study`);
  await page.goto(`/concept-cards/${cardSetId}`);
  await pending;
  // 登出按鈕在個人檔案頁；這裡由另一個分頁送出帳號變更，卡組頁仍開著、讀取還沒回來。
  await page.evaluate(() => {
    const channel = new BroadcastChannel("studydy-account");
    channel.postMessage("identity-changed");
    channel.close();
  });
  await expect(page.getByRole("heading", { name: "登入你的帳戶" })).toBeVisible();
  release();
  // 第二帳號只得到空卡組列表，舊卡組仍由 API 拒絕。
  await page.route(`**/v1/card-sets/${cardSetId}/study`, (route) => json(route, { schema: "api-error/v1", request_id: sessionId, reason_code: "RESOURCE_NOT_FOUND", retryable: false, message: "Request could not be completed." }, 404));
  const stranger = { schema: "learner-identity/v1", learner_id: "77777777-7777-4777-8777-777777777777" };
  await page.route("**/v1/session/login", (route) => json(route, stranger));
  await page.route("**/v1/session/refresh", (route) => json(route, stranger));
  await page.route("**/v1/card-sets", (route) => json(route, { schema: "card-set-list/v1", card_sets: [] }));
  await page.getByLabel("Email", { exact: true }).fill("second@example.test");
  await page.getByLabel("密碼", { exact: true }).fill("Synthetic password 42");
  await page.getByRole("button", { name: "登入", exact: true }).click();
  await page.getByRole("navigation", { name: "主要導覽" }).getByRole("link", { name: /^翻卡片/ }).click();
  await expect(page.getByRole("region", { name: "空卡組引導" })).toBeVisible();
  await page.goto(`/concept-cards/${cardSetId}`);
  // 別人的卡組一律顯示「找不到」，不提供永遠不會成功的重新讀取。
  await expect(page.getByRole("heading", { name: "找不到這個卡組" })).toBeVisible();
  await expect(page.locator(".flashcard")).toHaveCount(0);
});

test("account change from another tab removes an open card source dialog", async ({ page }) => {
  await mockCards(page, { saved: true });
  await page.goto(`/concept-cards/${cardSetId}`);
  await showCardBack(page);
  await openSources(page);
  await page.getByRole("button", { name: "Synthetic.pdf · 第 1 頁" }).click();
  await expect(page.getByRole("dialog", { name: "教材來源" })).toBeVisible();
  // 另一個 channel instance 模擬其他分頁送出的正式帳號變更事件。
  await page.evaluate(() => {
    const channel = new BroadcastChannel("studydy-account");
    channel.postMessage("identity-changed");
    channel.close();
  });
  await expect(page.getByRole("heading", { name: "登入你的帳戶" })).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.locator(".flashcard")).toHaveCount(0);
});

test('saved material card review keeps the chat entry in the material rail',async({page})=>{
 await mockCards(page,{saved:true});
 for(const width of [1440,390]){
  await page.setViewportSize({width,height:900});await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await showCardBack(page);
  await expect(page.locator('.visual-concept-card')).toBeVisible();
  await expectChatInMaterialRail(page, width);
 }
});

test("large decks read only the first batches and jump directly to a distant concept", async ({ page }) => {
  const { view } = await mockCards(page, { saved: true, many: true, savedCount: 31 });
  view.relations = [];
  const reads: number[] = [];
  await page.route(`**/v1/card-sets/${cardSetId}/cards?*`, route => { reads.push(Number(new URL(route.request().url()).searchParams.get('offset'))); return route.fallback(); });
  await page.route('**/knowledge-structures/*', route => route.abort());
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await showCardBack(page);
  await expect(page.locator('canvas.visual-concept-card')).toBeVisible();
  await expect.poll(() => reads.includes(8)).toBe(true);
  expect(reads).not.toContain(16); expect(reads).not.toContain(24);
  await showCardList(page);
  await page.getByRole('navigation', { name: '選擇概念卡' }).getByRole('button', { name: view.concepts[30].label, exact: true }).click();
  await showCardBack(page);
  await expect(page.locator('canvas.visual-concept-card')).toHaveAttribute('aria-label', `${view.concepts[30].label}視覺化概念卡`);
  await showCardBack(page);
  await expect(page.locator('canvas.visual-concept-card')).toBeVisible();
  expect(reads).toContain(24); expect(reads).not.toContain(16);
  expect(await page.evaluate(() => window.cardEncodingCount)).toBe(0);
});

test("next and previous preserve continuation pages across batch boundaries", async ({ page }) => {
  const fixture = await mockCards(page, { saved: true, many: true });
  const { view } = fixture;
  view.relations = [];
  for (const index of [7, 23]) {
    const concept = view.concepts[index];
    concept.claims = Array.from({ length: 7 }, (_, i) => ({ ...structuredClone(concept.claims[0]),
      claim_id: `claim:sha256:${(index * 100 + i).toString(16).padStart(64, '0')}`, text: `教材第 ${i + 1} 則重點。` }));
  }
  fixture.setDesigns(Object.fromEntries([7, 23].map(index => {
    const card = view.concepts[index];
    const texts = card.claims.map(claim => claim.text);
    return [card.concept_id, sourceDesign(card, [texts.slice(0, 4).join("\n"), texts.slice(4).join("\n")])];
  })));
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  const canvas = page.locator('canvas.visual-concept-card');
  await showCardList(page);
  const concepts = page.getByRole('navigation', { name: '選擇概念卡' });
  await concepts.getByRole('button', { name: view.concepts[7].label, exact: true }).click();
  await showCardBack(page);
  await expect(canvas).toHaveAttribute('data-image-count', '2');
  await page.getByRole('button', { name: '下一張', exact: true }).click();
  await showCardBack(page);
  await expect(canvas).toHaveAttribute('data-image-index', '2');
  await page.getByRole('button', { name: '下一張', exact: true }).click();
  await showCardBack(page);
  await expect(canvas).toHaveAttribute('aria-label', `${view.concepts[8].label}視覺化概念卡`);
  await page.getByRole('button', { name: '上一張', exact: true }).click();
  await showCardBack(page);
  await expect(canvas).toHaveAttribute('aria-label', `${view.concepts[7].label}視覺化概念卡`);
  await showCardBack(page);
  await expect(canvas).toHaveAttribute('data-image-index', '2');
  await showCardList(page);
  await concepts.getByRole('button', { name: view.concepts[24].label, exact: true }).click();
  await showCardBack(page);
  await expect(canvas).toHaveAttribute('aria-label', `${view.concepts[24].label}視覺化概念卡`);
  await page.getByRole('button', { name: '上一張', exact: true }).click();
  await showCardBack(page);
  await expect(canvas).toHaveAttribute('aria-label', `${view.concepts[23].label}視覺化概念卡`);
  await showCardBack(page);
  await expect(canvas).toHaveAttribute('data-image-index', '2');
});

// 學習標記 mock：marked 為一開始已標記的概念索引與標記；需要加強是標成不熟的卡（依概念順序）。
async function mockMarks(page: Page, view: ReturnType<typeof structureView>, { marked = {} as Record<number, "forgot" | "remembered">, failFirstPost = false, conflictOnce = false, listed = true } = {}) {
  const marks = new Map(Object.entries(marked).map(([index, rating]) => [view.concepts[Number(index)].concept_id, { rating, count: 1 }]));
  const posts: { key: string | undefined; body: { concept_id: string; rating: string; expected_review_count: number } }[] = [];
  let failed = false, conflicted = false;
  const summary = (setFilter: string | null) => {
    const ids = view.concepts.map(c => c.concept_id);
    const count = (rating: string) => ids.filter(id => marks.get(id)?.rating === rating).length;
    const weak = ids.filter(id => marks.get(id)?.rating === "forgot");
    return {
      schema: "card-reviews/v2", forgot_count: count("forgot"),
      // 已移到新版的舊卡組不列入標記統計（listed = false）。
      sets: listed ? [{ card_set_id: cardSetId, card_count: ids.length, forgot_count: count("forgot"), remembered_count: count("remembered") }] : [],
      marks: setFilter && listed ? ids.filter(id => marks.has(id)).map(id => ({ card_set_id: cardSetId, concept_id: id, rating: marks.get(id)!.rating, review_count: marks.get(id)!.count })) : [],
      cards: !listed ? [] : weak.map(id => {
        const { concept_id, label, claims } = view.concepts.find(c => c.concept_id === id)!;
        return { card_set_id: cardSetId, card_set_name: "資料結構 · 核心概念", material_id: materialId, material_name: "資料結構講義.pdf",
          knowledge_structure_revision: structureRevision, source_resolver: decodeURIComponent(view.source_resolver),
          review_count: marks.get(id)!.count, card: { concept_id, label, claims } };
      }),
    };
  };
  await page.route("**/v1/card-reviews*", route => json(route, summary(new URL(route.request().url()).searchParams.get("card_set_id"))));
  await page.route(`**/v1/card-sets/${cardSetId}/reviews`, route => {
    const body = route.request().postDataJSON();
    posts.push({ key: route.request().headers()["idempotency-key"], body });
    if (failFirstPost && !failed) { failed = true; return route.abort("connectionreset"); }
    const before = marks.get(body.concept_id)?.count ?? 0;
    if (conflictOnce && !conflicted) {
      conflicted = true;
      marks.set(body.concept_id, { rating: "remembered", count: before + 1 });
      return json(route, { schema: "api-error/v1", request_id: sessionId, reason_code: "CARD_REVIEW_CONFLICT", retryable: false, message: "Request could not be completed." }, 409);
    }
    expect(body.expected_review_count).toBe(before);
    marks.set(body.concept_id, { rating: body.rating, count: before + 1 });
    return json(route, { schema: "card-review/v2", card_set_id: cardSetId, concept_id: body.concept_id, rating: body.rating,
      review_count: before + 1, reviewed_at: "2026-10-21T04:00:00Z" });
  });
  return { posts };
}

test("needs-work row opens its own page that shows the original cards one at a time and finishes the round", async ({ page }) => {
  const { view } = await mockCards(page, { saved: true });
  const { posts } = await mockMarks(page, view, { marked: { 0: "forgot", 1: "forgot" } });
  await page.goto("/concept-cards");
  await expect(page.getByRole("article", { name: "資料結構 · 核心概念" }).locator(".card-review-due")).toHaveText("需要加強 2 張");
  const strip = page.getByRole("region", { name: "需要加強" });
  await expect(strip).toContainText("有 2 張卡片你還不熟");
  // 概念卡頁只有一列入口；加強在獨立頁進行（全部卡組）。
  await strip.getByRole("button", { name: "開始加強" }).click();
  await expect(page).toHaveURL(/\/concept-cards\/review$/);
  await expect(page.getByRole("heading", { name: "需要加強", level: 1 })).toBeVisible();
  await expect(page.locator(".card-dock-count")).toContainText("1 / 2");
  // 卡片是卡組瀏覽時的同一張概念卡：圖卡、完整重點與來源。
  const stage = page.getByRole("article", { name: "需要加強：堆疊（Stack）" });
  await showCardBack(page);
  await expect(stage.locator(".visual-concept-card, .concept-card").first()).toBeVisible();
  await showCardBack(page);
  await expect(stage.locator(".card-page-ref")).toBeVisible();
  await expect(stage.getByRole("group", { name: "標記「堆疊（Stack）」熟不熟" }).getByRole("button")).toHaveText(["還不熟1", "熟悉了2"]);
  await showCardBack(page);
  await stage.getByRole("button", { name: "熟悉" }).click();
  await expect(page.locator(".cards-study-notice")).toHaveText("已標成熟悉，離開需要加強。");
  await expect(page.locator(".card-dock-count")).toContainText("2 / 2");
  await showCardBack(page);
  await page.getByRole("article", { name: "需要加強：陣列（Array）" }).getByRole("button", { name: "不熟" }).click();
  await expect(page.getByText("這一輪加強完成！")).toBeVisible();
  await expect(page.locator(".card-review-done")).toContainText("標成熟悉 1 張，仍不熟 1 張");
  await expect(page.getByRole("button", { name: "再加強一輪" })).toBeVisible();
  expect(posts.map(p => [p.body.concept_id === view.concepts[0].concept_id, p.body.rating, p.body.expected_review_count])).toEqual([[true, "remembered", 1], [false, "forgot", 1]]);
  expect(new Set(posts.map(p => p.key)).size).toBe(2);
  await page.getByRole("button", { name: "回到翻卡片" }).first().click();
  await expect(page).toHaveURL(/\/concept-cards$/);
});

test("a failed mark keeps the card and retries with the same intent key", async ({ page }) => {
  const { view } = await mockCards(page, { saved: true });
  const { posts } = await mockMarks(page, view, { marked: { 0: "forgot", 1: "forgot" }, failFirstPost: true });
  await page.goto("/concept-cards/review");
  const stage = page.getByRole("article", { name: "需要加強：堆疊（Stack）" });
  await showCardBack(page);
  await stage.getByRole("button", { name: "不熟" }).click();
  await expect(stage.getByRole("alert")).toContainText("標記尚未保存");
  await expect(page.locator(".card-dock-count")).toContainText("1 / 2");
  await stage.getByRole("button", { name: "重試" }).click();
  await expect(page.locator(".cards-study-notice")).toHaveText("已標成不熟，下一輪還會出現。");
  expect(posts.length).toBe(2);
  expect(posts[0].key).toBe(posts[1].key);
});

test("a mark conflict from another tab moves on without counting twice", async ({ page }) => {
  const { view } = await mockCards(page, { saved: true });
  const { posts } = await mockMarks(page, view, { marked: { 0: "forgot", 1: "forgot" }, conflictOnce: true });
  await page.goto("/concept-cards/review");
  await showCardBack(page);
  await page.getByRole("article", { name: "需要加強：堆疊（Stack）" }).getByRole("button", { name: "熟悉" }).click();
  await expect(page.locator(".cards-study-notice")).toHaveText("上一張卡已在其他頁面標記過，這裡不重複標記。");
  await expect(page.getByRole("article", { name: "需要加強：陣列（Array）" })).toBeVisible();
  expect(posts.length).toBe(1);
});

test("material needs-work entry opens a review of only this material's card sets and returns to the material", async ({ page }) => {
  const { view } = await mockCards(page, { saved: true });
  await mockMarks(page, view, { marked: { 0: "forgot", 1: "forgot" } });
  await page.goto(`/materials/${materialId}/concept-cards`);
  const strip = page.getByRole("region", { name: "不熟的卡" });
  await expect(strip).toContainText("這份教材有 2 張卡片你還不熟");
  const read = page.waitForRequest(request => new URL(request.url()).pathname === "/v1/card-reviews" && new URL(request.url()).searchParams.has("material_id"));
  await strip.getByRole("button", { name: "去看不熟的卡" }).click();
  await expect(page).toHaveURL(new RegExp(`/materials/${materialId}/concept-cards/review$`));
  // 只讀這份教材的需要加強；頁首仍是教材頁首（概念卡分頁）。
  const params = new URL((await read).url()).searchParams;
  expect(params.get("material_id")).toBe(materialId);
  expect(params.has("card_set_id")).toBe(false);
  const tabs = page.getByRole("navigation", { name: "教材導覽" });
  // 側欄「翻卡片」的名稱帶著這份教材的不熟卡數。
  await expect(tabs.getByRole("link", { name: /^翻卡片/ })).toHaveAttribute("aria-current", "page");
  await expect(page.locator(".card-review-heading")).toContainText("這份教材各卡組中標成不熟的卡片");
  // 混合多個卡組時標示卡組名稱；同一份教材內不再重複教材名稱。
  await expect(page.locator(".card-review-heading .cards-study-meta")).toContainText("資料結構 · 核心概念");
  await showCardBack(page);
  await page.getByRole("article", { name: "不熟的卡：堆疊（Stack）" }).getByRole("button", { name: "熟悉" }).click();
  await expect(page.getByRole("article", { name: "不熟的卡：陣列（Array）" })).toBeVisible();
  await showCardBack(page);
  await page.getByRole("article", { name: "不熟的卡：陣列（Array）" }).getByRole("button", { name: "熟悉" }).click();
  await expect(page.getByText("這一輪加強完成！")).toBeVisible();
  await page.getByRole("button", { name: "回到翻卡片", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/materials/${materialId}/concept-cards$`));
});

test("card set strengthening preserves the collection return destination", async ({ page }) => {
  const { view } = await mockCards(page, { saved: true });
  await mockMarks(page, view, { marked: { 0: "forgot", 1: "forgot" } });
  await page.goto("/concept-cards");
  await page.getByRole("button", { name: "開始翻卡" }).click();
  const link = page.getByRole("button", { name: /不熟的卡 2 張/ });
  await expect(link).toContainText("去看不熟的卡");
  await link.click();
  await expect(page).toHaveURL(new RegExp(`/materials/${materialId}/concept-cards/${cardSetId}/review$`));
  await expect(page.locator(".card-review-heading")).toContainText("資料結構 · 核心概念");
  await showCardBack(page);
  await page.getByRole("article", { name: "不熟的卡：堆疊（Stack）" }).getByRole("button", { name: "熟悉" }).click();
  await expect(page.locator(".card-dock-count")).toContainText("2 / 2");
  await page.getByRole("button", { name: "回到翻卡片" }).click();
  await expect(page).toHaveURL(/\/concept-cards$/);
  await page.getByRole("button", { name: "開始翻卡", exact: true }).click();
  await expect(page.getByRole("button", { name: /不熟的卡 1 張/ })).toBeVisible();
});

test("browsing marks the current card and an unmarked set needs no strengthening", async ({ page }) => {
  const { view } = await mockCards(page, { saved: true });
  const { posts } = await mockMarks(page, view);
  await page.goto("/concept-cards");
  await expect(page.locator(".card-review-due")).toHaveCount(0);
  const libraryStrip = page.getByRole("region", { name: "需要加強" });
  await expect(libraryStrip).toContainText("目前沒有，瀏覽卡組時把不熟的卡片標起來");
  await expect(libraryStrip.getByRole("button")).toHaveCount(0);
  await page.getByRole("button", { name: "開始翻卡" }).click();
  // 沒有不熟的卡片時不顯示需要加強入口。
  await expect(page.locator(".cards-weak-link")).toHaveCount(0);
  const marks = page.getByRole("group", { name: "標記「堆疊（Stack）」熟不熟" });
  await expect(marks.getByRole("button")).toHaveText(["還不熟1", "熟悉了2"]);
  await expect(marks.getByRole("button", { name: "不熟" })).toHaveAttribute("aria-pressed", "false");
  await showCardBack(page);
  await marks.getByRole("button", { name: "不熟" }).click();
  await expect(marks.getByRole("button", { name: "不熟" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("button", { name: /不熟的卡 1 張/ })).toBeVisible();
  // 已標記的卡再改標：送出的次數接續目前的標記次數。
  await showCardBack(page);
  await marks.getByRole("button", { name: "熟悉" }).click();
  expect(posts.map(p => [p.body.rating, p.body.expected_review_count])).toEqual([["forgot", 0], ["remembered", 1]]);
});

test("a card set left out of the marks summary (moved to a new version) offers no marking", async ({ page }) => {
  const { view } = await mockCards(page, { saved: true });
  const { posts } = await mockMarks(page, view, { marked: { 0: "forgot" }, listed: false });
  await page.goto(`/concept-cards/${cardSetId}`);
  await showCardBack(page);
  await expect(page.locator(".visual-concept-card, .concept-card").first()).toBeVisible();
  await expect(page.locator(".card-dock .review-grades")).toHaveCount(0);
  await expect(page.locator(".cards-weak-link")).toHaveCount(0);
  expect(posts).toEqual([]);
});

test("formula labels render in card navigation, both faces and concept previews", async ({ page }) => {
  const { view } = await mockCards(page, { saved: true, savedCount: 2 });
  const label = String.raw`$p_\theta(x \mid c)$`;
  view.concepts[0].label = label;
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await expect(page.locator(".card-list-label").first().locator(".katex")).toHaveCount(1);
  await expect(page.locator(".card-practice-front h2 .katex")).toHaveCount(1);
  await showCardBack(page);
  await openSources(page);
  await expect(page.locator(".flashcard-details h2 .katex")).toHaveCount(1);
  await expect(page.locator(".flashcard-relation").first().locator(".katex")).toHaveCount(1);
  await page.goto(mapPath + "/create-cards");
  const preview = page.getByRole("button", { name: `預覽「${label}」`, exact: true });
  await expect(preview.locator("strong .katex")).toHaveCount(1);
  await preview.click();
  await expect(page.locator(".cards-preview h4 .katex")).toHaveCount(1);
  await expect(page.getByRole("checkbox", { name: label, exact: true })).toBeChecked();
});

test("strengthening can skip and revisit, but records each concept once and completes only after all are processed", async ({ page }) => {
  const { view } = await mockCards(page, { saved: true });
  const { posts } = await mockMarks(page, view, { marked: { 0: "forgot", 1: "forgot" } });
  await page.goto("/concept-cards/review");
  await expect(page.getByRole("button", { name: "熟悉了", exact: true })).toBeDisabled();
  await page.locator(".cards-study-stage").press("2");
  expect(posts).toHaveLength(0);
  await page.locator(".cards-study-stage").press("ArrowRight");
  await expect(page.locator(".card-practice-front")).toContainText("陣列（Array）");
  await showCardBack(page);
  await expect(page.getByRole("button", { name: "熟悉了", exact: true })).toBeEnabled();
  await page.locator(".cards-study-stage").press("2");
  await expect(page.locator(".card-practice-front")).toContainText("堆疊（Stack）");
  await page.locator(".cards-study-stage").press("ArrowRight");
  await showCardBack(page);
  await expect(page.getByRole("button", { name: "熟悉了", exact: true })).toBeDisabled();
  await expect(page.getByRole("button", { name: "熟悉了", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".card-face-chip")).toContainText("本輪已標成熟悉");
  expect(posts).toHaveLength(1);
  await page.locator(".cards-study-stage").press("ArrowLeft");
  await showCardBack(page);
  await expect(page.getByRole("button", { name: "還不熟", exact: true })).toBeEnabled();
  await page.locator(".cards-study-stage").press("1");
  await expect(page.getByText("這一輪加強完成！")).toBeVisible();
  expect(posts.map(post => post.body.rating)).toEqual(["remembered", "forgot"]);
});

test("strengthening swaps cards and retains focus without rereading the deck", async ({ page }) => {
  const { view } = await mockCards(page, { saved: true, many: true, count: 4 });
  await mockMarks(page, view, { marked: { 0: "forgot", 1: "forgot", 2: "forgot" } });
  let studyReads = 0;
  page.on("request", request => { if (new URL(request.url()).pathname === `/v1/card-sets/${cardSetId}/study`) studyReads++; });
  await page.goto("/concept-cards/review");
  const stage = page.locator(".card-review-stage");
  await expect(page.locator(".card-practice-face")).toBeVisible();
  await showCardBack(page);
  await expect(page.getByRole("button", { name: "熟悉了", exact: true })).toBeEnabled();
  for (const [key, label] of [["ArrowRight", view.concepts[1].label], ["ArrowRight", view.concepts[2].label], ["ArrowLeft", view.concepts[1].label]]) {
    await stage.press(key);
    await expect(page.getByRole("article", { name: `需要加強：${label}` })).toBeVisible();
    // 新卡從正面開始，沒翻面不能標記。
    await expect(page.locator(".card-practice-face.is-front")).toBeVisible();
    await expect(page.getByRole("button", { name: "熟悉了", exact: true })).toBeDisabled();
    await expect(page.locator(".card-review-stage")).toBeFocused();
  }
  expect(studyReads).toBe(1);
});

test("strengthening previous crosses to the last face of the preceding concept", async ({ page }) => {
  let releaseArtwork!: () => void;
  const artwork = new Promise<void>(resolve => { releaseArtwork = resolve; });
  await page.route("**/assets/ConceptCardArtwork-*.js", async route => { await artwork; await route.continue(); });
  const fixture = await mockCards(page, { saved: true });
  fixture.view.relations = [];
  const concept = fixture.view.concepts[0];
  concept.claims = Array.from({ length: 7 }, (_, index) => ({ ...structuredClone(concept.claims[0]), claim_id: `claim:sha256:${(index + 100).toString(16).padStart(64, "0")}`, text: `第 ${index + 1} 則教材重點。` }));
  const texts = concept.claims.map(claim => claim.text);
  fixture.setDesigns({ [concept.concept_id]: sourceDesign(concept, [texts.slice(0, 4).join("\n"), texts.slice(4).join("\n")]) });
  await mockMarks(page, fixture.view, { marked: { 0: "forgot", 1: "forgot" } });
  await page.goto("/concept-cards/review");
  await showCardList(page);
  await page.getByRole("navigation", { name: "選擇概念卡" }).getByRole("button", { name: fixture.view.concepts[1].label }).click();
  await page.locator(".cards-study-stage").press("ArrowLeft");
  await showCardBack(page);
  releaseArtwork();
  await expect(page.locator("canvas.visual-concept-card")).toHaveAttribute("data-image-index", "2");
});

test("clicking the card flips it; the page reference opens sources without flipping and Space does nothing", async ({ page }) => {
  await mockCards(page, { saved: true });
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  const face = page.locator(".card-practice-face");
  await expect(face).toHaveClass(/is-front/);
  await expect(page.getByRole("button", { name: /翻面|翻回正面/ })).toHaveCount(0);
  await page.locator(".card-practice-front").click();
  await expect(face).toHaveClass(/is-back/);
  await expect(page.locator(".visual-concept-card")).toBeVisible();
  await expect(page.getByText("翻回正面")).toHaveCount(0);
  await page.locator(".cards-study-stage").press("Space");
  await expect(face).toHaveClass(/is-back/);
  const ref = page.locator(".card-page-ref");
  await expect(ref).toHaveText("教材第 1 頁");
  await ref.click();
  await expect(page.getByRole("region", { name: "完整重點與來源" })).toBeVisible();
  await expect(face).toHaveClass(/is-back/);
  await page.getByRole("region", { name: "完整重點與來源" }).getByText("後進先出").click();
  await expect(face).toHaveClass(/is-back/);
  await page.getByRole("region", { name: "完整重點與來源" }).getByRole("button", { name: "關閉" }).click();
  await expect(page.getByRole("region", { name: "完整重點與來源" })).toHaveCount(0);
  await page.locator(".visual-concept-card").click();
  await expect(face).toHaveClass(/is-front/);
  await expect(page.locator(".card-page-ref")).toHaveCount(0);
  await page.locator(".card-face-flip").focus();
  await page.keyboard.press("Enter");
  await expect(face).toHaveClass(/is-back/);
});
