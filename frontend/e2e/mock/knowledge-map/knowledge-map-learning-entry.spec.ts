/**
 * 驗證從知識地圖進入學習或作答紀錄。
 *
 * 涵蓋情境：接續已存進度、讀取既有結果、首次開題，以及切換目的地時忽略晚到回應。
 * 測試環境：以 mock API 回應驅動前端。
 */

import { answerPaper } from "../../fixtures/answer-paper";
import { outlineView } from "../../fixtures/knowledge-read-views.mjs";
import { expect, test, type Page } from "@playwright/test";
import type { StudyWorkspaceView } from "../../../src/api/contracts";
import { diagnosisView } from "../../fixtures/learning-diagnosis";
import { studyLayoutFixture } from "../../fixtures/study-layout.mjs";
import {
  materialId,
  runId,
  sessionId,
  artifactId,
  structureRevision,
  firstConcept,
  secondConcept,
  structureView,
  run,
  session,
  progress,
  json,
  mockKnowledgeMapApi,
  openMapConcept,
} from "../../fixtures/knowledge-map";

const mapPath = `/materials/${materialId}/runs/${runId}/knowledge-structures/${encodeURIComponent(structureRevision)}`;
type SavedSession = ReturnType<typeof session> & { run_id: string };

for (const stage of ["preparing", "ready", "failed", "no-safe", "remediation"] as const) {
  test(`map entry resumes existing ${stage} state without recreating assessment`, async ({ page }) => {
    const fixture = await studyLayoutFixture(page, stage === "remediation" ? "ready" : stage,
      { wrong: [], kind: stage === "remediation" ? "remediation" : "diagnostic" });
    let snapshot: StudyWorkspaceView;
    page.on("response", async response => {
      if (response.url().includes("/workspace?") && response.ok()) {
        // 刻意 reload 可能中止前一次 resume；保留最近完整收到的 fixture snapshot。
        try { snapshot = await response.json(); } catch { /* navigation cancelled this read */ }
      }
    });
    await fixture.open();
    await expect.poll(() => !!snapshot).toBe(true);
    const sid = snapshot!.session.study_session_id;
    const mid = snapshot!.session.material_id;
    const rid = snapshot!.run_id;
    const revision = snapshot!.outline.knowledge_structure_revision;
    const published = { ...run, run_id: rid, material_id: mid,
      output_binding: { ...run.output_binding, knowledge_structure_revision: revision } };
    await page.route(`**/v1/materials/${mid}`, route => json(route, {
      ...materialWithHistory([]), material_id: mid, source_artifact_id: snapshot.source_artifact_id,
      head_revision: revision, latest_attempt: published,
      available_structures: [{ run_id: rid, knowledge_structure_revision: revision, created_at: run.created_at, status: "succeeded" }],
      study_sessions: [{ ...snapshot.session, run_id: rid }],
    }));
    await page.route(`**/v1/material-processing-runs/${rid}`, route => json(route, published));
    await page.route(url => decodeURIComponent(url.pathname) === `/v1/materials/${mid}/knowledge-structures/${revision}/outline`,
      route => json(route, outlineView(fixture.knowledgeStructure, mid, rid)));
    await page.route(`**/v1/study-sessions/${sid}/map-progress`, route => json(route, snapshot.progress));
    const map = fixture.path.split("/study-sessions/")[0];
    if (stage !== "remediation") {
      snapshot!.progress.concept_states.forEach(state => {
        state.attempts = 0;
        state.status = "not_started";
      });
    }
    await page.goto(map);
    if (stage !== "remediation") {
      await page.getByRole("link", { name: "學習進度", exact: true }).click();
      await expect(page.getByRole("region", { name: "答題紀錄" })).toContainText("還沒有答題紀錄");
      await page.getByRole("link", { name: "知識地圖", exact: true }).click();
    }
    if (stage === "remediation") {
      await page.getByRole("link", { name: "學習進度", exact: true }).click();
      await page.getByRole("button", { name: /^查看與練習/ }).first().click();
    } else {
      await openMapConcept(page, "伺服器");
      await page.getByRole("button", { name: "開始挑戰", exact: true }).click();
    }
    await expect(page).toHaveURL(new RegExp(`/study-sessions/${sid}`));
    await page.reload();
    if (stage === "preparing") await expect(page.getByRole("progressbar", { name: "準備進度" })).toBeVisible();
    if (stage === "ready") await expect(page.locator(".assessment-set-item")).toHaveCount(1);
    if (stage === "remediation") {
      await expect(page.locator(".assessment-set-item")).toHaveCount(1);
      await expect(page.locator(".question-paper-heading")).toContainText("伺服器");
    }
    if (stage === "failed") await expect(page.getByRole("button", { name: "再試一次", exact: true })).toBeEnabled();
    if (stage === "no-safe") await expect(page.getByText("此概念目前無法提供可靠檢測", { exact: true })).toBeVisible();
    expect(fixture.requests.filter((r: { path: string }) => /\/study-sessions/.test(r.path))).toEqual([]);
    if (stage === "ready") {
      await answerPaper(page, [0, 0, 0, 0]);
      await page.getByRole("button", { name: "交卷", exact: true }).click();
      await expect(page.locator(".question-result-summary")).toContainText("答對 4／4 題");
    }
    if (stage === "failed") {
      await page.getByRole("button", { name: "再試一次", exact: true }).click();
      await expect(page.getByRole("progressbar", { name: "準備進度" })).toBeVisible();
      expect(fixture.requests.filter((r: { path: string }) => r.path.endsWith("/retry"))).toHaveLength(1);
    }
    if (stage === "remediation") {
      // 作答中是專注模式，沒有側欄；重新整理後直接進來，「×」回到這份教材的學習進度。
      await page.getByRole("button", { name: "離開作答", exact: true }).click();
      await expect(page).toHaveURL(new RegExp(`${map.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}/progress$`));
      return;
    }
    await page.getByRole("link", { name: "知識地圖", exact: true }).click();
    await expect(page.getByRole("dialog", { name: "概念詳情" }).getByRole("heading", { name: "伺服器", exact: true })).toBeVisible();
    if (stage === "ready") await expect(page.getByRole("dialog", { name: "概念詳情" })).toContainText("已完成");
  });
}

function materialWithHistory(studies: SavedSession[], publishedRun = run) {
  const revision = publishedRun.output_binding.knowledge_structure_revision;
  return {
    schema: "material-library-item/v1",
    material_id: materialId,
    source_artifact_id: artifactId,
    display_name: "Data structures.pdf",
    size_bytes: 100,
    created_at: publishedRun.created_at,
    latest_attempt: publishedRun,
    head_revision: revision,
    available_structures: [
      {
        run_id: publishedRun.run_id,
        knowledge_structure_revision: revision,
        created_at: publishedRun.created_at,
        status: "succeeded",
      },
    ],
    study_sessions: studies,
  };
}

// 學習進度的答題紀錄：按鈕依 map-progress 的 assessment_cycles 決定去哪，不一律呼叫 study-start。
async function openRecords(page: Page, stage: "completed" | "ready", scenario: Record<string, unknown> = {}, pendingConcept = false) {
  const fixture = await studyLayoutFixture(page, stage, { wrong: [], ...scenario });
  let snapshot: StudyWorkspaceView;
  page.on("response", async response => { if (response.url().includes("/workspace?") && response.ok()) { try { snapshot = await response.json(); } catch { /* 非 JSON 回應略過 */ } } });
  await fixture.open(); await expect.poll(() => !!snapshot).toBe(true);
  const { session: sessionView } = snapshot!;
  const view = outlineView(fixture.knowledgeStructure, sessionView.material_id, snapshot!.run_id);
  const mid = sessionView.material_id, sid = sessionView.study_session_id, rid = snapshot!.run_id, revision = view.knowledge_structure_revision;
  const published = { ...run, run_id: rid, material_id: mid, output_binding: { ...run.output_binding, knowledge_structure_revision: revision } };
  await page.route(`**/v1/materials/${mid}`, route => json(route, { ...materialWithHistory([]), material_id: mid, source_artifact_id: snapshot.source_artifact_id, head_revision: revision, latest_attempt: published, available_structures: [{ run_id: rid, knowledge_structure_revision: revision, created_at: run.created_at, status: "succeeded" }], study_sessions: [{ ...sessionView, run_id: rid }] }));
  await page.route(`**/v1/material-processing-runs/${rid}`, route => json(route, published));
  await page.route(url => decodeURIComponent(url.pathname) === `/v1/materials/${mid}/knowledge-structures/${revision}/outline`, route => json(route, view));
  await page.route(`**/v1/study-sessions/${sid}/map-progress`, route => json(route, snapshot.progress));
  const conceptId = snapshot!.progress.concept_states[0].concept_id;
  snapshot!.progress.concept_states[0].attempts = Math.max(1, snapshot!.progress.concept_states[0].attempts);
  // 要再練分頁只列未完成的概念；已學會分頁列後端回報的 strengths。
  if (pendingConcept) snapshot!.progress.concept_states[0].status = "needs_review";
  const strength = { concept_id: conceptId, label: "伺服器", points: [] };
  await page.route("**/learning-diagnosis", route => json(route, { ...diagnosisView(mid, revision),
    ...(pendingConcept ? { recommendations: [{ concept_id: conceptId, label: "伺服器", reason: "先複習。" }] } : { strengths: [strength] }) }));
  await page.goto(fixture.path.split("/study-sessions/")[0]);
  await page.getByRole("link", { name: "學習進度", exact: true }).click();
  await expect(page).not.toHaveURL(/study-sessions/);
  return { fixture, records: page.getByRole("region", { name: "答題紀錄" }), conceptId };
}
const studyStarts = (fixture: { requests: { path: string }[] }) => fixture.requests.filter(r => r.path.endsWith("/study-start"));

for (const tab of [/^要再練 /, /^已學會 /, /^全部 /]) {
  test(`record button on ${tab} opens the previous result without study-start`, async ({ page }) => {
    const { fixture, records } = await openRecords(page, "completed", {}, tab.source.includes("要再練"));
    await records.getByRole("button", { name: tab }).click();
    await records.getByRole("button", { name: /^查看與練習/ }).first().click();
    await expect(page).toHaveURL(/assessment-sets\//);
    await expect(page.getByRole("button", { name: "回地圖", exact: true })).toBeVisible();
    // 「再練一次」在「繼續下一個概念」和「回地圖」之間。
    await expect(page.locator(".assessment-set-actions button").evaluateAll(buttons => buttons.map(b => b.textContent)))
      .resolves.toEqual(expect.arrayContaining(["再練一次", "回地圖"]));
    expect(studyStarts(fixture)).toHaveLength(0);
    if (!tab.source.includes("全部")) return;
    await page.getByRole("button", { name: "再練一次", exact: true }).click();
    await expect(page.getByRole("progressbar", { name: "準備進度" })).toBeVisible();
    expect(fixture.requests.filter(r => r.path.endsWith("/assessment-sets"))).toHaveLength(1);
    expect(studyStarts(fixture)).toHaveLength(0);
  });
}

test("record button resumes an in-progress set without study-start", async ({ page }) => {
  const { fixture, records } = await openRecords(page, "ready");
  await records.getByRole("button", { name: /^查看與練習/ }).first().click();
  await expect(page).toHaveURL(/assessment-sets\//);
  await expect(page.locator(".assessment-set-item")).toHaveCount(1);
  expect(studyStarts(fixture)).toHaveLength(0);
});

test("record button of an inherited concept starts a new assessment once", async ({ page }) => {
  const { fixture, records } = await openRecords(page, "completed", { inheritedCheck: true });
  await records.getByRole("button", { name: /^查看與練習/ }).first().click();
  await expect(page).toHaveURL(/assessment-sets\//);
  expect(studyStarts(fixture)).toHaveLength(1);
});
for (const destination of ["leave", "material", "run", "structure"] as const) {
  test(`late study start cannot navigate after ${destination} changes`, async ({ page }) => {
    await mockKnowledgeMapApi(page);
    await page.addInitScript(() => {
      const readJson = Response.prototype.json;
      Response.prototype.json = async function () {
        const value = await readJson.call(this);
        if (value.schema === "study-start/v2" && this.url.endsWith("/study-start"))
          setTimeout(() => document.documentElement.dataset.studyResponseRead = "true", 0);
        return value;
      };
    });
    let release!: () => void;
    const blocked = new Promise<void>(resolve => { release = resolve; });
    const starts: unknown[] = [];
    await page.route(`**/v1/materials/${materialId}/study-start`, async route => {
      starts.push(route.request().postDataJSON());
      await blocked;
      return json(route, { schema: "study-start/v2", session: { ...session(), current_concept_id: secondConcept }, selected_set_id: null, });
    });
    await page.goto(mapPath);
    await openMapConcept(page, "Array");
    await page.getByRole("button", { name: "開始挑戰", exact: true }).click();
    await expect.poll(() => starts.length).toBe(1);
    const nextPath = destination === "leave" ? "/materials"
      : destination === "material" ? mapPath.replace(materialId, "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
      : destination === "run" ? mapPath.replace(runId, "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
      : mapPath.replace(encodeURIComponent(structureRevision), encodeURIComponent(`knowledge-structure:sha256:${"9".repeat(64)}`));
    await page.evaluate(path => { window.history.pushState(null, "", path); window.dispatchEvent(new PopStateEvent("popstate")); }, nextPath);
    release();
    await expect(page.locator("html")).toHaveAttribute("data-study-response-read", "true");
    expect(new URL(page.url()).pathname).toBe(nextPath);
    expect(starts).toHaveLength(1);
  });
}

test("restoring a saved assessment normalizes the URL without downloading resume twice", async ({ page }) => {
  const fixture = await studyLayoutFixture(page, "ready", { wrong: [] });
  const resumes: string[] = [];
  const setReads: string[] = [];
  page.on("request", request => {
    if (/\/v1\/study-sessions\/[^/]+\/assessment-sets\/[^/?]+$/.test(request.url())) setReads.push(request.url());
    if (request.url().includes("/workspace?")) resumes.push(request.url());
  });
  await fixture.open();
  await expect(page).toHaveURL(/assessment-sets/);
  await expect(page.locator(".assessment-set-item")).toHaveCount(1);
  expect(resumes).toHaveLength(1);
  expect(setReads).toEqual([]);
  // 真正切換到歷史題組及重新整理仍須讀取其正確 snapshot。
  await page.goto(fixture.historyPath);
  await expect(page.getByRole("heading", { name: "本輪檢測結果", exact: true })).toBeVisible();
  expect(resumes).toHaveLength(2);
  expect(new URL(resumes[1]).searchParams.get("set_id")).toBe(fixture.historyPath.split("/").at(-1));
  await page.reload();
  await expect(page.getByRole("heading", { name: "本輪檢測結果", exact: true })).toBeVisible();
  expect(resumes).toHaveLength(3);
});
