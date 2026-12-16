/**
 * 驗證概念卡的單張與整組 PNG 匯出。
 *
 * 涵蓋情境：下載檔名、像素保真、分批匯出、額度限制，以及下載失敗後的重試。
 * 測試環境：由 card-mocks.ts 提供卡組，visual-concept-cards 與 canvas-cards 測試輔助檔提供樣本及繪圖檢查，PNG 由瀏覽器編碼。
 */

import { cardDrawing, drawnText, expectCardTextFits } from "../../fixtures/canvas-cards";
import { visualCase } from "../../fixtures/visual-concept-cards";
import { expect, test } from "@playwright/test";
import { materialId, sessionId, json } from "../../fixtures/knowledge-map";
import { cardSetId, showCardBack, openSources, sourceDesign, mockCards } from "./card-mocks";

test("whole PNG card exports grounded content and preserves reading navigation", async ({ page }) => {
  const fixture = await mockCards(page, { saved: true, long: true });
  const { view } = fixture;
  const first = view.concepts[0];
  first.claims.push(...Array.from({ length: 4 }, (_, i) => ({ ...structuredClone(first.claims[0]), claim_id: `claim:sha256:${(i + 7).toString(16).repeat(64)}`, text: `重點 ${i + 1}：` + "長英文 ABCD 與中文條件。".repeat(20) })));
  first.claims[0].evidence[0].source_name = "資料結構講義.pdf";
  first.claims[0].evidence[0].normalized_page = 7;
  fixture.setDesigns({ [first.concept_id]: sourceDesign(first, ["保留所有必要條件與符號。", "最後一個條件不可遺漏：x != 0。"]) });
  await page.goto(`/concept-cards/${cardSetId}`);
  await showCardBack(page);
  const image = page.locator("canvas.visual-concept-card");
  await showCardBack(page);
  await expect(image).toBeVisible();
  await showCardBack(page);
  expect(await drawnText(page)).not.toMatch(/STUDYDY|教材版本待複核|概念關係/);
  await expectCardTextFits(page);
  const dimensions = await image.evaluate((canvas: HTMLCanvasElement) => [canvas.width, canvas.height]);
  const downloaded = page.waitForEvent("download");
  await openSources(page);
  await page.getByRole("button", { name: "下載 PNG" }).click();
  const download = await downloaded;
  expect(download.suggestedFilename()).toBe("資料結構講義-01-堆疊（Stack）-1.png");
  const stream = (await download.createReadStream())!;
  const chunks = [];
  for await (const chunk of stream) chunks.push(chunk);
  const png = Buffer.concat(chunks);
  expect([...png.subarray(0, 8)]).toEqual([137, 80, 78, 71, 13, 10, 26, 10]);
  expect(await page.evaluate(async base64 => {
    const image = new Image();
    image.src = `data:image/png;base64,${base64}`;
    await image.decode();
    return [image.naturalWidth, image.naturalHeight];
  }, png.toString("base64"))).toEqual(dimensions);
  await showCardBack(page);
  await openSources(page);
  await expect(page.locator(".flashcard-content")).toContainText("最後一個條件不可遺漏：x != 0。");
  await page.getByRole("button", { name: "資料結構講義.pdf · 第 7 頁", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "教材來源" })).toBeVisible();
  await page.keyboard.press("Escape");
  const imageCount = Number(await image.getAttribute("data-image-count"));
  for (let i = 0; i < imageCount; i++) await page.getByRole("button", { name: "下一張", exact: true }).click();
  await showCardBack(page);
  await expect(image).toHaveAttribute("aria-label", "陣列（Array）視覺化概念卡");
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await page.reload();
  await showCardBack(page);
  await expect(page.locator("canvas.visual-concept-card")).toBeVisible();
  await showCardBack(page);
  await expect(page.locator(".visual-concept-card")).toHaveAttribute("title", `堆疊（Stack）｜概念卡 · 1/${await image.getAttribute("data-image-count")}`);
});

test("sparse PNG card keeps review status without inventing points", async ({ page }) => {
  const { view } = await mockCards(page, { saved: true });
  view.status.quality = "needs_review";
  view.relations = [];
  await page.goto(`/concept-cards/${cardSetId}`);
  await showCardBack(page);
  expect(await drawnText(page)).toContain("堆疊遵循後進先出");
  await showCardBack(page);
  expect(await drawnText(page)).not.toContain("教材版本待複核");
  await showCardBack(page);
  await openSources(page);
  await expect(page.locator(".flashcard-review")).toHaveText("教材版本待複核");
});

test("PNG encoding preserves the pixels drawn on Canvas", async ({ page }) => {
  const { view } = await mockCards(page, { saved: true });
  Object.assign(view, visualCase("code"));
  await page.addInitScript(() => {
    // 保留瀏覽器原生編碼，再解碼同一張下載圖，才能比較編碼前後的像素。
    const encode = HTMLCanvasElement.prototype.toBlob;
    HTMLCanvasElement.prototype.toBlob = function (callback, type, quality) {
      const context = this.getContext("2d")!;
      const expected = context.getImageData(0, 0, this.width, this.height).data;
      encode.call(this, async blob => {
        const image = new Image(), url = URL.createObjectURL(blob!);
        image.src = url;
        await image.decode();
        context.clearRect(0, 0, this.width, this.height);
        context.drawImage(image, 0, 0);
        const actual = context.getImageData(0, 0, this.width, this.height).data;
        (window as Window & { pngPixelsMatch?: boolean }).pngPixelsMatch = expected.every((value, i) => value === actual[i]);
        URL.revokeObjectURL(url);
        callback(blob);
      }, type, quality);
    };
  });
  await page.goto(`/concept-cards/${cardSetId}`);
  await showCardBack(page);
  await expect(page.locator("canvas.visual-concept-card")).toBeVisible();
  expect(await page.evaluate(() => window.cardEncodingCount)).toBe(0);
  const downloading = page.waitForEvent("download");
  await openSources(page);
  await page.getByRole("button", { name: "下載 PNG", exact: true }).click();
  await downloading;
  expect(await page.evaluate(() => (window as Window & { pngPixelsMatch?: boolean }).pngPixelsMatch)).toBe(true);
});

test("designed icons are compact, embedded in downloads and keep sources in details", async ({ page }) => {
  const { view } = await mockCards(page, { saved: true });
  view.relations = [];
  view.concepts[0].label = "印表機";
  view.concepts[0].claims[0].text = "印表機把文件輸出到紙張。";
  view.concepts[0].claims[0].evidence[0].quote = view.concepts[0].claims[0].text;
  await page.setViewportSize({ width: 1536, height: 960 });
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await showCardBack(page);
  const image = page.locator("canvas.visual-concept-card");
  await showCardBack(page);
  await expect(image).toBeVisible();
  expect((await image.boundingBox())!.width).toBeLessThanOrEqual(970);
  expect((await image.boundingBox())!.height).toBeLessThanOrEqual(640);
  expect((await cardDrawing(page)).iconStrokes).toBeGreaterThan(0);
  await showCardBack(page);
  expect(await drawnText(page)).not.toMatch(/STUDYDY|圖解筆記|教材版本待複核/);
  await expect(page.locator(".visual-card svg")).toHaveCount(0);
  await showCardBack(page);
  await openSources(page);
  await expect(page.locator('.flashcard-point p').first()).toHaveText(view.concepts[0].claims[0].text);
  await expect(page.getByRole('region', { name: '概念重點來源' })).toBeVisible();
});

test("PNG download failure does not hide the canvas and can be retried", async ({ page }) => {
  await mockCards(page, { saved: true });
  await page.addInitScript(() => {
    const encode = HTMLCanvasElement.prototype.toBlob;
    HTMLCanvasElement.prototype.toBlob = function (callback) {
      HTMLCanvasElement.prototype.toBlob = encode;
      callback(null);
    };
  });
  await page.goto(`/concept-cards/${cardSetId}`);
  const canvas = page.locator("canvas.visual-concept-card");
  await showCardBack(page);
  await expect(canvas).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await openSources(page);
  await page.getByRole("button", { name: "下載 PNG", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveText("PNG 下載失敗，請再試一次。");
  await showCardBack(page);
  await expect(canvas).toBeVisible();
  const downloaded = page.waitForEvent("download");
  await openSources(page);
  await page.getByRole("button", { name: "下載 PNG", exact: true }).click();
  expect((await downloaded).suggestedFilename()).toMatch(/\.png$/);
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("a late download cannot replace the next card or trigger an obsolete download", async ({ page }) => {
  await mockCards(page, { saved: true });
  await page.addInitScript(() => {
    const encode = HTMLCanvasElement.prototype.toBlob;
    HTMLCanvasElement.prototype.toBlob = function (callback, type, quality) {
      HTMLCanvasElement.prototype.toBlob = encode;
      (window as Window & { finishFirstPng?: () => void }).finishFirstPng = () => encode.call(this, callback, type, quality);
    };
  });
  await page.goto(`/concept-cards/${cardSetId}`);
  await showCardBack(page);
  await expect(page.locator('canvas.visual-concept-card')).toBeVisible();
  const downloads: string[] = [];
  page.on('download', item => downloads.push(item.suggestedFilename()));
  await openSources(page);
  await page.getByRole('button', { name: '下載 PNG', exact: true }).click();
  await expect.poll(() => page.evaluate(() => typeof (window as Window & { finishFirstPng?: () => void }).finishFirstPng)).toBe("function");
  await page.getByRole("button", { name: "下一張", exact: true }).click();
  await showCardBack(page);
  const image = page.locator("canvas.visual-concept-card");
  await showCardBack(page);
  await expect(image).toHaveAttribute("aria-label", "陣列（Array）視覺化概念卡");
  await page.evaluate(async () => {
    (window as Window & { finishFirstPng?: () => void }).finishFirstPng!();
    await new Promise(resolve => setTimeout(resolve, 100));
  });
  await showCardBack(page);
  await expect(image).toHaveAttribute("aria-label", "陣列（Array）視覺化概念卡");
  expect(downloads).toEqual([]);
});

test("whole deck export sends bounded batches for 148 concepts and preserves every card face", async ({ page }) => {
  test.setTimeout(90000);
  await mockCards(page, { saved: true, many: true, count: 148 });
  const uid = "66666666-6666-4666-8666-666666666666";
  const images: { concept_id: string; page: number; png: string }[] = [];
  const sizes: number[] = [];
  await page.route(`**/v1/card-sets/${cardSetId}/exports`, route => {
    expect(route.request().postDataJSON()).toEqual({ version: 1, format: "zip" });
    return json(route, { upload_id: uid });
  });
  await page.route(`**/v1/card-sets/${cardSetId}/exports/${uid}`, route => {
    const body = route.request().postDataJSON();
    expect(route.request().method()).toBe("PUT");
    expect(body.offset).toBe(images.length);
    expect(body.images.length).toBeLessThanOrEqual(2);
    sizes.push(Buffer.byteLength(route.request().postData()!));
    images.push(...body.images);
    return json(route, { received: images.length });
  });
  await page.route(`**/v1/card-sets/${cardSetId}/exports/${uid}/download`, route =>
    route.fulfill({ status: 200, contentType: "application/zip", headers: { "Content-Disposition": "attachment; filename*=UTF-8''cards.zip" }, body: "zip" }));
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  const controls = page.getByRole("menu", { name: "下載整組卡片" });
    await page.getByRole("button", { name: "下載整組卡片", exact: true }).click();
  const download = page.waitForEvent("download");
  await controls.getByRole("menuitem", { name: "全部卡面 PNG（ZIP）", exact: true }).click();
  expect((await download).suggestedFilename()).toBe("cards.zip");
  expect(new Set(images.map(i => i.concept_id)).size).toBe(148);
  expect(images.every(i => i.png.startsWith("iVBOR"))).toBe(true);
  expect(sizes.length).toBeGreaterThanOrEqual(74);
  expect(Math.max(...sizes)).toBeLessThan(16 * 1024 * 1024);
  await test.info().attach("large-export-metrics", { contentType: "application/json", body: JSON.stringify({ concepts: 148, faces: images.length, requests: sizes.length, max_request_bytes: Math.max(...sizes), total_request_bytes: sizes.reduce((a, b) => a + b, 0) }) });
});

for (const [reason, status, message] of [
  ["EXPORT_ACTIVE_LIMIT", 409, "2 份"],
  ["EXPORT_SIZE_LIMIT", 413, "512 MiB"],
  ["EXPORT_PAGE_LIMIT", 413, "每個概念最多 16 張"],
] as const) {
  test(`card export quota ${reason} shows the limit and cleans a started upload`, async ({ page }) => {
    await mockCards(page, { saved: true });
    const uid = "66666666-6666-4666-8666-666666666666";
    let cancelled = 0;
    const failure = (route: Parameters<typeof json>[0]) => json(route, { schema: "api-error/v1", request_id: sessionId,
      reason_code: reason, retryable: false, message: "Request could not be completed." }, status);
    await page.route(`**/v1/card-sets/${cardSetId}/exports`, route => reason === "EXPORT_ACTIVE_LIMIT"
      ? failure(route) : json(route, { upload_id: uid }));
    await page.route(`**/v1/card-sets/${cardSetId}/exports/${uid}`, route => {
      if (route.request().method() === "DELETE") { cancelled++; return json(route, { cancelled: true }); }
      return failure(route);
    });
    await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
    const controls = page.getByRole("menu", { name: "下載整組卡片" });
    await page.getByRole("button", { name: "下載整組卡片", exact: true }).click();
    await controls.getByRole("menuitem", { name: "Anki（.apkg）", exact: true }).click();
    await expect(controls.getByRole("alert")).toContainText(message);
    expect(cancelled).toBe(reason === "EXPORT_ACTIVE_LIMIT" ? 0 : 1);
    await expect(controls.getByRole("menuitem", { name: "Anki（.apkg）", exact: true })).toBeEnabled();
  });
}

test("formula cards render the same math in readable details and the downloaded PNG", async ({page},testInfo) => {
  const fixture=await mockCards(page,{saved:true,savedCount:1});
  fixture.view.concepts[0].claims[0].text=String.raw`連乘 product_i、標準差 sqrt(d_k)、累積係數 alpha_bar_t、轉置 QK^T。公式 $\frac{a}{b}$。`;
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await showCardBack(page);
  const canvas=page.locator('canvas.visual-concept-card').first();await expect(canvas).toBeVisible();
  await openSources(page);
  await expect(page.locator('.flashcard-content .katex')).toHaveCount(5);
  await openSources(page);
  const downloadPromise=page.waitForEvent('download');await page.getByRole('button',{name:'下載 PNG',exact:true}).first().click();
  const download=await downloadPromise;await download.saveAs(testInfo.outputPath('formula-card.png'));
  expect(download.suggestedFilename()).toMatch(/\.png$/);
  for(const [width,height] of [[1440,900],[390,844]]){
    await page.setViewportSize({width,height});await page.screenshot({path:testInfo.outputPath(`formula-card-${width}.png`)});
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
  }
});

test("PNG names include material and deck order with cleaned concept titles", async ({ page }) => {
  let releaseArtwork!: () => void;
  const artwork = new Promise<void>(resolve => { releaseArtwork = resolve; });
  await page.route("**/assets/ConceptCardArtwork-*.js", async route => { await artwork; await route.continue(); });
  const fixture = await mockCards(page, { saved: true });
  fixture.view.relations = [];
  fixture.view.concepts[0].label = ' .A:/ ';
  fixture.view.concepts[1].label = 'a*';
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  for (const name of ["資料結構講義-01-A.png", "資料結構講義-02-a.png"]) {
    await showCardBack(page);
    const download = page.waitForEvent("download");
    await openSources(page);
    releaseArtwork();
    await expect(page.locator("canvas.visual-concept-card")).toBeVisible();
    await expect(page.getByRole("region", { name: "完整重點與來源" })).toBeVisible();
    await page.getByRole("button", { name: "下載 PNG", exact: true }).click();
    expect((await download).suggestedFilename()).toBe(name);
    if (name === "資料結構講義-01-A.png") await page.getByRole("button", { name: "下一張", exact: true }).click();
  }
});

test("saved design page identities still name and download every larger-font page", async ({page}) => {
  const fixture=await mockCards(page,{saved:true,long:true,savedCount:4});
  fixture.view.relations=[];
  fixture.view.concepts[0].claims[0].evidence[0].quote=fixture.view.concepts[0].claims[0].text;
  const card = fixture.view.concepts[0];
  const pages = ["保留所有必要條件與符號。", "檢查教材列出的限制。", "最後一個條件不可遺漏：x != 0。"];
  fixture.setDesigns({ [card.concept_id]: sourceDesign(card, pages) });
  await page.goto(`/materials/${materialId}/concept-cards/${cardSetId}`);
  await showCardBack(page);
  await expect(page.locator('canvas.visual-concept-card')).toHaveAttribute('data-image-count','3');
  for(let index=0;index<pages.length;index++){
    await showCardBack(page);
    expect(await drawnText(page)).not.toContain('原文節錄');
    const download=page.waitForEvent('download');
    await openSources(page);
    await page.getByRole('button',{name:'下載 PNG',exact:true}).click();
    expect(await(await download).failure()).toBeNull();
    if(index<pages.length-1)await page.getByRole('button',{name:'下一張',exact:true}).click();
  }
});
