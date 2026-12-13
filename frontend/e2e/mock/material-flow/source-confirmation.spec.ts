/**
 * 驗證初次與追加來源的確認流程。
 *
 * 涵蓋情境：檔案選取排序、預覽與移除、失敗轉換或空逐字稿的恢復、保留來源名稱。
 * 測試環境：以 mock API 回應驅動前端。
 */

import { materialSources } from "../../fixtures/material-sources";
import { emptyVersionMovePreview } from "../../fixtures/knowledge-map";
import { mockCreationSettings } from "../../fixtures/creation-settings";
import { expect, test, type Locator, type Page } from "@playwright/test";
import type {
  MaterialLibraryItem,
  MaterialProcessingRunView,
  SourceView,
} from "../../../src/api/contracts";
import { emptyCelebrationClaim, emptyLearningActivity, emptyCardReviews, learnerIdentity } from "../../fixtures/learning-activity";

const uuid = (seed: number) => `22222222-2222-4222-8222-${String(seed).padStart(12, "0")}`;
const materialId = uuid(1);
const oldRunId = uuid(2);
const newRunId = uuid(3);
const learnerId = uuid(99);
const revision = `knowledge-structure:sha256:${"a".repeat(64)}`;
const stamp = "2026-09-21T00:00:00Z";
const sourcesPath = `/materials/${materialId}/sources`;
const sourcesApi = `/v1/materials/${materialId}/sources`;
const intentKey = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

test.beforeEach(async ({ page }) => {
  await page.clock.install({ time: new Date(stamp) });
  await page.clock.pauseAt(new Date(stamp));
});

async function mockSources(page: Page, append = false) {
  const state = {
    sources: [
      ["Networks.pdf", "application/pdf"],
      [
        "Transport.pptx",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
      ],
      ["Applications.txt", "text/plain"],
    ].map(
      ([original_name, media_type], index): SourceView => ({
        source_id: uuid(10 + index),
        normalization_id: uuid(20 + index),
        display_name: original_name, analysis_mode: "full", analysis_page_count: 10, origin: "upload",
        duration_seconds: null, image_count: null, transcript_source: null, transcript_display_name: null,
        original_artifact_id: uuid(30 + index),
        normalized_artifact_id: uuid(40 + index),
        original_name,
        media_type,
        status: "ready",
        source_kind: "document",
        page_count: 10,
        error_code: null,
        included: append && index === 0,
      }),
    ),
    run: null as MaterialProcessingRunView | null,
    starts: [] as { schema: string; base_revision: string | null; normalization_ids: string[] }[],
    removed: [] as string[],
    retried: [] as string[],
  };
  const listing = () => materialSources(materialId, state.sources);
  const item = (): MaterialLibraryItem => ({
    schema: "material-library-item/v1",
    material_id: materialId,
    display_name: "網路概論",
    source_artifact_id: uuid(40),
    source_count: state.sources.length,
    size_bytes: 1024,
    created_at: stamp,
    latest_attempt: state.run,
    study_sessions: [],
    head_revision: append ? revision : null,
    available_structures: append
      ? [
          {
            run_id: oldRunId,
            knowledge_structure_revision: revision,
            status: "succeeded",
            created_at: stamp,
          },
        ]
      : [],
  });
  await page.route(/\/v[12]\//, (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/v1/learning-activity/celebrations/claim") {
      expect(route.request().method()).toBe("POST");
      return route.fulfill({ json: emptyCelebrationClaim });
    }
    switch (path) {
      case `/v1/materials/${materialId}/version-move`:
        expect(request.method()).toBe("GET");
        return route.fulfill({ json: emptyVersionMovePreview(materialId, revision) });
      case "/v1/session":
      case "/v1/session/refresh":
        expect(request.method()).toBe(path.endsWith("/refresh") ? "POST" : "GET");
        return route.fulfill({ json: learnerIdentity(learnerId) });
      case "/v1/source-capabilities":
        expect(request.method()).toBe("GET");
        return route.fulfill({
          json: {
            schema: "source-capabilities/v2", max_request_bytes: 104857600, max_images: 50, max_media_seconds: 7200, youtube: false,
            formats: [
              { extension: ".pdf", media_type: "application/pdf", max_bytes: 104857600, kind: "document" },
              { extension: ".txt", media_type: "text/plain", max_bytes: 104857600, kind: "document" },
            ],
          },
        });
      case `/v1/materials/${materialId}`:
        expect(request.method()).toBe("GET");
        return route.fulfill({ json: item() });
      case sourcesApi:
        expect(request.method()).toBe("GET");
        return route.fulfill({ json: listing() });
      case `/v1/materials/${materialId}/revisions`:
        expect(request.method()).toBe("POST");
        expect(request.headers()["idempotency-key"]).toMatch(intentKey);
        state.starts.push(request.postDataJSON());
        state.run = {
          schema: "material-processing-run/v1",
          input_source_set_id: uuid(40), analysis_saved: false,
          added_sources: [], existing_source_count: 0, structure_changes: null,
          completed_units: null, total_units: null,
          source_names: ["Synthetic.pdf"],
          auto_retry_count: 0,
          auto_retry_reason: null,
          run_id: newRunId,
          material_id: materialId,
          source_artifact_id: uuid(40),
          status: "pending",
          progress_stage: "queued",
          completed_pages: 0,
          total_pages: null,
          output_binding: null,
          error_code: null,
          cancel_requested_at: null,
          created_at: stamp,
          updated_at: stamp,
          completed_at: null,
          ...(append ? { base_revision: revision } : {}),
        };
        return route.fulfill({ status: 202, json: state.run });
      case `/v1/material-processing-runs/${newRunId}`:
        expect(request.method()).toBe("GET");
        if (!state.run) throw new Error("RUN_NOT_STARTED");
        return route.fulfill({ json: state.run });
      case `${sourcesApi}/${uuid(12)}`:
        expect(request.method()).toBe("DELETE");
        state.removed.push(uuid(12));
        state.sources = state.sources.filter((source) => source.source_id !== uuid(12));
        return route.fulfill({ json: listing() });
      case `${sourcesApi}/${uuid(22)}/retry`:
        expect(request.method()).toBe("POST");
        state.retried.push(uuid(22));
        Object.assign(state.sources[2], {
          status: "ready",
          normalized_artifact_id: uuid(42),
          source_kind: "document",
        page_count: 10,
          error_code: null,
        });
        return route.fulfill({ json: listing() });
      // 外殼的慶祝動畫讀取學習活動；這些案例不涉及學習紀錄。
      case "/v1/learning-activity":
        return route.fulfill({ json: emptyLearningActivity });
      default:
        // 側欄「翻卡片」的不熟卡數；這些案例沒有卡片。
        if (path === "/v1/card-reviews") return route.fulfill({ json: emptyCardReviews });
        throw new Error(`Unexpected source confirmation request: ${request.method()} ${path}`);
    }
  });
  const settings = !append ? await mockCreationSettings(page) : null;
  return { state, listing, settings };
}

const sourceRow = (page: Page, name: string) =>
  page.getByRole("listitem", { name, exact: true });

async function readyRows(page: Page) {
  const rows = page.locator(".source-row");
  await expect(rows).toHaveCount(3);
  return rows;
}

for (const width of [1536, 390])
  test.describe(`source confirmation at ${width}px`, () => {
    test.use({ viewport: { width, height: width === 390 ? 844 : 1024 }, hasTouch: width === 390 });
    const activate = (locator: Locator) => (width === 390 ? locator.tap() : locator.click());

    test("initial confirmation previews, removes and submits sources in the chosen order", async ({
      page,
      context,
    }) => {
      const { state } = await mockSources(page);
      await context.route(`**/v1/artifacts/${uuid(40)}`, (route) => {
        return route.fulfill({ contentType: "text/plain", body: "Synthetic preview destination" });
      });
      await page.goto(sourcesPath);
      await expect(page.getByRole("heading", { name: "確認教材", exact: true })).toBeVisible();
      await expect(page.getByRole("button",{name:"問小幫手", exact: true })).toHaveCount(0);
      const hero = (await page.locator('.flow-head').boundingBox())!, rail = (await page.locator('.rail').boundingBox())!;
      // 標題區在側欄右邊（手機在頂端那一列下方），保留留白。
      expect(hero.x).toBeGreaterThanOrEqual(16);
      if (page.viewportSize()!.width > 720) expect(hero.x).toBeGreaterThanOrEqual(rail.x+rail.width+16);
      else expect(hero.y).toBeGreaterThanOrEqual(rail.y+rail.height+16);
      expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
      const rows = await readyRows(page);
      const start = page.getByRole("button", { name: "開始分析教材", exact: true });
      await expect(start).toBeEnabled();
      await rows.first().getByRole("link", { name: "預覽 PDF", exact: true }).focus();
      await page.keyboard.press("Tab");
      await expect(rows.first().getByRole("link", { name: "下載原檔", exact: true })).toBeFocused();
      const popup = page.waitForEvent("popup");
      await activate(rows.first().getByRole("link", { name: "預覽 PDF", exact: true }));
      const preview = await popup;
      await expect(preview).toHaveURL(new RegExp(`/v1/artifacts/${uuid(40)}$`));
      await preview.close();
      await expect(
        page.getByRole("button", { name: "上移 Networks.pdf", exact: true }),
      ).toBeDisabled();
      await expect(
        page.getByRole("button", { name: "下移 Applications.txt", exact: true }),
      ).toBeDisabled();
      await page.getByRole("button", { name: "上移 Transport.pptx", exact: true }).focus();
      await page.keyboard.press("Enter");
      await expect(rows.locator(".source-name")).toHaveText([
        "Transport.pptx",
        "Networks.pdf",
        "Applications.txt",
      ]);
      await activate(
        sourceRow(page, "Applications.txt")
          .getByRole("button", { name: "移除", exact: true }),
      );
      await expect(rows).toHaveCount(2);
      expect(state.removed).toEqual([uuid(12)]);
      expect(state.starts).toEqual([]);
      await activate(start);
      await expect(page.getByRole("heading", { name: "等待開始處理", exact: true })).toBeVisible();
      await expect(page.getByRole("button",{name:"問小幫手", exact: true })).toHaveCount(0);
      await expect(page).toHaveURL(new RegExp(`/runs/${newRunId}$`));
      expect(state.starts).toEqual([
        {
          schema: "material-revision-create/v1",
          base_revision: null,
          normalization_ids: [uuid(21), uuid(20)],
        },
      ]);
    });

    test("append confirmation excludes existing and unselected sources, and recovers failed conversion", async ({
      page,
    }) => {
      const { state } = await mockSources(page, true);
      await page.goto(sourcesPath);
      await expect(page.locator('.source-inclusion-summary')).toHaveText('目前地圖使用 1 份 · 2 份尚未納入地圖');
      await expect(page.getByText('尚未納入目前地圖', {exact: true})).toHaveCount(2);
      await expect(page.getByText('目前地圖使用中', {exact: true})).toHaveCount(1);
      await expect(page.getByRole("heading", { name: "原始檔案", exact: true })).toBeVisible();
      const rows = await readyRows(page);
      await expect(rows.first().getByRole("button", { name: "移除", exact: true })).toHaveCount(0);
      await expect(page.getByRole("button", { name: /^(上移|下移) / })).toHaveCount(0);
      const start = page.getByRole("button", { name: "確認新增並更新地圖", exact: true });
      const application = sourceRow(page, "Applications.txt");
      const job = state.sources[2];
      Object.assign(job, {
        status: "failed",
        normalized_artifact_id: null,
        source_kind: "document",
        page_count: null,
        error_code: "NORMALIZATION_FAILED",
      });
      await page.reload();
      await expect(application.getByRole("status")).toHaveText("轉換失敗");
      await activate(application.getByRole("checkbox"));
      await expect(start).toBeEnabled();
      await expect(page.locator(".source-summary")).toHaveText("本次新增 1 份教材 · 共 10 頁");
      await activate(application.getByRole("checkbox"));
      await expect(start).toHaveCount(0);
      await activate(application.getByRole("button", { name: "重試轉換", exact: true }));
      await expect(start).toBeEnabled();
      expect(state.retried).toEqual([uuid(22)]);
      await activate(application.getByRole("checkbox"));
      await expect(page.locator(".source-summary")).toHaveText("本次新增 1 份教材 · 共 10 頁");
      expect(state.starts).toEqual([]);
      await activate(start);
      await expect(page.getByRole("heading", { name: "正在更新教材", exact: true })).toBeVisible();
      await expect(page).toHaveURL(new RegExp(`/runs/${newRunId}$`));
      expect(state.starts).toEqual([
        {
          schema: "material-revision-create/v1",
          base_revision: revision,
          normalization_ids: [uuid(21)],
        },
      ]);
      await page.goto(sourcesPath);
      await expect(page.getByRole("button", { name: "查看處理狀態", exact: true })).toBeEnabled();
      const choices = page.getByRole("checkbox");
      await expect(choices).toHaveCount(2);
      for (const choice of await choices.all()) await expect(choice).toBeDisabled();
      await expect(page.getByRole("button",{name:"新增來源",exact:true})).toHaveCount(0);
    });

    test("upload queue retries one file with the same intent and waits for source confirmation", async ({
      page,
    }) => {
      const { state, listing } = await mockSources(page);
      const uploadKeys: string[] = [];
      let releaseUpload!: () => void;
      const uploadGate = new Promise<void>((resolve) => {
        releaseUpload = resolve;
      });
      let releaseRefresh!: () => void;
      const refreshGate = new Promise<void>((resolve) => {
        releaseRefresh = resolve;
      });
      let holdRefresh = false;
      const extra: SourceView = {
        source_id: uuid(13),
        normalization_id: uuid(23),
        display_name: "Extra.txt", analysis_mode: "full", analysis_page_count: null, origin: "upload",
        duration_seconds: null, image_count: null, transcript_source: null, transcript_display_name: null,
        original_artifact_id: uuid(33),
        original_name: "Extra.txt",
        media_type: "text/plain",
        included: false,
        status: "running",
        normalized_artifact_id: null,
        source_kind: "document",
        page_count: null,
        error_code: null,
      };
      await page.route(`**${sourcesApi}`, async (route) => {
        const request = route.request();
        if (request.method() === "POST") {
          expect(request.headers()["x-material-name"]).toBe("Extra.txt");
          uploadKeys.push(request.headers()["idempotency-key"]);
          if (uploadKeys.length === 1) {
            await uploadGate;
            return route.abort("connectionreset");
          }
          state.sources.push(extra);
          holdRefresh = true;
        } else {
          expect(request.method()).toBe("GET");
          if (holdRefresh) await refreshGate;
        }
        return route.fulfill({ json: listing() });
      });
      await page.goto(sourcesPath);
      await activate(page.getByRole("button", {name:"新增來源",exact:true}));
      await expect(page).toHaveURL(`${sourcesPath}/new`);
      await expect(page.getByLabel("選擇新增教材", { exact: true })).toBeEnabled();
      const chooser = page.waitForEvent("filechooser");
      await activate(page.getByLabel("選擇新增教材", {exact:true}));
      await (
        await chooser
      ).setFiles([
        { name: "Extra.txt", mimeType: "text/plain", buffer: Buffer.from("extra") },
        { name: "image.jpg", mimeType: "image/jpeg", buffer: Buffer.from("image") },
      ]);
      const local = page.locator(".chosen-file");
      const start = page.getByRole("button", { name: "開始分析教材", exact: true });
      await expect(local).toHaveCount(1);
      await expect(local.getByRole("status")).toContainText("準備上傳");
      await expect(local.getByRole("link")).toHaveCount(0);
      await expect(page.locator("#source-selection-error")).toContainText("image.jpg");
      await expect(start).toHaveCount(0);
      const primary = page.locator(".upload-page .tool-stage-footer .primary-button");
      await activate(page.getByRole("button", { name: "上傳並確認來源", exact: true }));
      await expect(local.getByRole("status")).toContainText("上傳中");
      await expect(primary).toHaveText("正在上傳…");
      await expect(primary).toBeDisabled();
      releaseUpload();
      await expect(local.getByRole("status")).toContainText("上傳失敗");
      await expect(local.getByRole("alert")).toBeVisible();
      await expect(local.getByRole("button", { name: "移除 Extra.txt", exact: true })).toBeEnabled();
      await activate(page.getByRole("button", { name: "重試未完成的上傳", exact: true }));
      await expect(page).toHaveURL(sourcesPath);
      releaseRefresh();
      await expect(local).toHaveCount(0);
      await expect(page.locator(".source-row")).toHaveCount(4);
      const row = sourceRow(page, "Extra.txt");
      await expect(row.getByRole("status")).toHaveText("正在轉換…");
      await expect(page.locator(".source-summary")).toHaveText("3 份已準備 · 1 份正在轉換");
      Object.assign(extra, { status: "ready", normalized_artifact_id: uuid(43), page_count: 10 });
      await page.clock.runFor(3_000);
      await expect(start).toBeEnabled();
      await expect(row.getByRole("link", { name: "預覽 PDF", exact: true })).toHaveAttribute(
        "href",
        `/v1/artifacts/${uuid(43)}`,
      );
      await expect(row.getByRole("link", { name: "下載原檔", exact: true })).toHaveAttribute(
        "href",
        `/v1/artifacts/${uuid(33)}/download`,
      );
      await expect(page.locator(".source-summary")).toHaveText("4 份教材 · 共 40 頁");
      expect(uploadKeys).toHaveLength(2);
      expect(uploadKeys[0]).toMatch(intentKey);
      expect(uploadKeys[1]).toBe(uploadKeys[0]);
      expect(state.sources.filter((source) => source.source_id === extra.source_id)).toHaveLength(
        1,
      );
      expect(state.starts).toEqual([]);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      );
    });
  });


for(const append of [false,true])test(`add source page shares upload steps and returns to the original material in ${append?'published':'confirmation'} view`,async({page},testInfo)=>{
 await mockSources(page,append);
 await page.route('**/v1/source-capabilities',route=>route.fulfill({json:{schema:'source-capabilities/v2',max_request_bytes:104857600,max_images:50,max_media_seconds:7200,youtube:true,formats:[{extension:'.pdf',media_type:'application/pdf',max_bytes:104857600,kind:'document'}]}}));
 await page.goto(sourcesPath);
 await page.getByRole('button',{name:'新增來源',exact:true}).click();
 await expect(page).toHaveURL(`${sourcesPath}/new`);
 await expect(page.getByRole('heading',{name:'幫這座島加新材料',exact:true})).toBeVisible();
 await expect(page.locator('.upload-types')).toContainText('PDF');
 await expect(page.getByLabel('YouTube 影片網址',{exact:true})).toBeVisible();
 for(const [width,height] of [[1440,900],[1024,768],[390,844]]){
  await page.setViewportSize({width,height});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 }
 await page.reload();
 await expect(page.getByLabel('選擇新增教材',{exact:true})).toBeEnabled();
 await page.getByRole('button',{name:'返回原始檔案',exact:true}).click();
 await expect(page).toHaveURL(sourcesPath);
 await page.getByRole('button',{name:'新增來源',exact:true}).click();
 await page.getByLabel('YouTube 影片網址',{exact:true}).fill('https://www.youtube.com/watch?v=dQw4w9WgXcQ');
 await page.getByRole('button',{name:'加入影片',exact:true}).click();
 await expect(page.locator('.chosen-file')).toContainText('YouTube 影片');
 await expect(page.getByRole('button',{name:'上傳並確認來源',exact:true})).toBeEnabled();
});

for(const append of [false,true])test(`source display names drive labels and search in ${append?'published':'confirmation'} view`,async({page},testInfo)=>{
 const {state}=await mockSources(page,append);
 Object.assign(state.sources[0],{original_name:'【生成式 AI】淺談圖像生成模型 Diffusion Model 原理與實際應用.youtube',display_name:'【生成式 AI】淺談圖像生成模型 Diffusion Model 原理與實際應用',media_type:'application/vnd.studydy.youtube+json',source_kind:'youtube',page_count:7,duration_seconds:833,image_count:null,transcript_source:'uploader_subtitles',transcript_display_name:'YouTube 上傳者字幕'});
 Object.assign(state.sources[1],{original_name:'架構圖（圖片）.zip',display_name:'3 張圖片',media_type:'application/zip',source_kind:'image',page_count:3,duration_seconds:null,image_count:3,transcript_source:null,transcript_display_name:null});
 await page.goto(sourcesPath);
 const video=page.getByRole('listitem',{name:'【生成式 AI】淺談圖像生成模型 Diffusion Model 原理與實際應用',exact:true}),pictures=page.getByRole('listitem',{name:'3 張圖片',exact:true});
 await expect(video.locator('.source-name')).toHaveText('【生成式 AI】淺談圖像生成模型 Diffusion Model 原理與實際應用');await expect(video.locator('.source-name')).toHaveAttribute('title','【生成式 AI】淺談圖像生成模型 Diffusion Model 原理與實際應用');await expect(pictures.locator('.source-name')).toHaveText('3 張圖片');
 await expect(video.locator('.source-metadata')).toContainText('YouTube · 13:53');
 await expect(pictures.locator('.source-metadata')).toContainText('3 張圖片');
 await expect(page.locator(append ? '.source-panel-head' : '.source-list-card')).toContainText('共 10 頁 · 3 張圖片 · 影音 13 分 53 秒');
 await page.route(`**/v1/materials/${materialId}/sources/${state.sources[0].normalization_id}/transcript`,route=>route.fulfill({json:{schema:'source-transcript/v1',text:'已保存逐字稿預覽（測試內容）\n第二段原文'}}));
 const opener=video.getByRole('button',{name:'查看逐字稿',exact:true});
 await opener.click();
 const dialog=page.getByRole('dialog',{name:'【生成式 AI】淺談圖像生成模型 Diffusion Model 原理與實際應用',exact:true});
 await expect(dialog).toContainText('逐字稿來源：YouTube 上傳者字幕');
 await expect(dialog.locator('.source-transcript-text')).toHaveText('已保存逐字稿預覽（測試內容）\n第二段原文');
 for(const [width,height] of [[1440,900],[1024,768],[390,844]]){
  await page.setViewportSize({width,height});await page.screenshot({path:testInfo.outputPath(`transcript-${append?'published':'confirmation'}-${width}.png`),animations:'disabled'});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 }
 await page.keyboard.press('Escape');await expect(dialog).toHaveCount(0);await expect(opener).toBeFocused();
 await opener.click();await dialog.getByRole('button',{name:'關閉逐字稿'}).click();await expect(opener).toBeFocused();
 await expect(pictures.getByRole('link',{name:'下載原檔',exact:true})).toHaveAttribute('href',`/v1/artifacts/${state.sources[1].original_artifact_id}/download`);
 if(!append)await expect(page.getByRole('button',{name:'上移 3 張圖片',exact:true})).toBeVisible();
 for(const [width,height] of [[1440,900],[1300,900],[1200,900],[1024,768],[390,844]]){
  await page.setViewportSize({width,height});await page.screenshot({path:testInfo.outputPath(`source-names-${append?'published':'confirmation'}-${width}.png`),animations:'disabled'});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 }
 if(append){await page.getByRole('searchbox',{name:'搜尋原始檔案',exact:true}).fill('3 張圖片');await expect(page.locator('.source-row')).toHaveCount(1);await expect(pictures).toBeVisible();}
});

for (const append of [false, true]) test(`empty transcripts explain silence and retry only failed sources in ${append ? 'published' : 'confirmation'} view`, async ({ page }) => {
 const {state} = await mockSources(page, append);
 Object.assign(state.sources[0], {original_name:'已完成語音.wav',display_name:'已完成語音.wav',media_type:'audio/wav',source_kind:'audio',transcript_source:'whisper',transcript_display_name:'本機 Whisper'});
 Object.assign(state.sources[2], {original_name:'未辨識到語音.wav',display_name:'未辨識到語音.wav',media_type:'audio/wav',source_kind:'audio',status:'failed',error_code:'TRANSCRIPT_EMPTY',normalized_artifact_id:null,page_count:null});
 await page.route(`**/v1/materials/${materialId}/sources/${state.sources[0].normalization_id}/transcript`, route => route.fulfill({json:{schema:'source-transcript/v1',text:append ? ' \n\t ' : ''}}));
 await page.goto(sourcesPath);
 const failed = page.getByRole('listitem',{name:'未辨識到語音.wav',exact:true});
 await expect(failed.getByRole('status')).toHaveText('這段沒有辨識到語音');
 await failed.getByRole('button',{name:'重新辨識',exact:true}).click();
 await expect.poll(() => state.retried).toEqual([state.sources[2].normalization_id]);
 const ready = page.getByRole('listitem',{name:'已完成語音.wav',exact:true});
 await ready.getByRole('button',{name:'查看逐字稿',exact:true}).click();
 const dialog = page.getByRole('dialog',{name:'已完成語音.wav',exact:true});
 await expect(dialog.getByRole('status')).toHaveText('這段沒有辨識到語音');
 await expect(ready.getByRole('button',{name:'重新辨識',exact:true})).toHaveCount(0);
 await expect(dialog.getByRole('button',{name:'重新辨識',exact:true})).toHaveCount(0);
});
