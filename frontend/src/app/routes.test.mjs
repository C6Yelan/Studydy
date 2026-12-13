/**
 * 核對前端路由與網址的契約。
 *
 * 主要內容：有效路由往返、不合法網址、全站與教材內清單路徑。
 * 關係：由 npm test 執行，直接測試 routes.ts。
 * 流程位置：測試網址 → 路由解析與序列化 → 核對頁面和正式路徑。
 */

import assert from "node:assert/strict";
import test from "node:test";

import { readRoute, routePath } from "./routes.ts";

const materialId = "11111111-1111-4111-8111-111111111111";
const runId = "22222222-2222-4222-8222-222222222222";
const studySessionId = "33333333-3333-4333-8333-333333333333";
const structureRevision = `knowledge-structure:sha256:${"d".repeat(64)}`;
const materialRunPath = `/materials/${materialId}/runs/${runId}`;
const mapPath = `${materialRunPath}/knowledge-structures/${encodeURIComponent(structureRevision)}`;
const studyPath = `${mapPath}/study-sessions/${studySessionId}`;

test("routes use expected paths and round trip", () => {
  for (const [route, path] of [
    [{ name: "home" }, "/"],
    [{ name: "materials" }, "/materials"],
    [{ name: "concept-cards" }, "/concept-cards"],
    [{ name: "card-set", cardSetId: materialId }, `/concept-cards/${materialId}`],
    [{ name: "card-set-edit", cardSetId: materialId }, `/concept-cards/${materialId}/edit`],
    [{ name: "card-review" }, "/concept-cards/review"],
    [{ name: "card-review", cardSetId: materialId }, `/concept-cards/${materialId}/review`],
    [{ name: "card-review", materialId }, `/materials/${materialId}/concept-cards/review`],
    [{ name: "card-set-create", materialId, runId, structureRevision }, `${mapPath}/create-cards`],
    [{ name: "upload" }, "/upload"],
    [{ name: "profile" }, "/profile"],
    [{ name: "achievements" }, "/achievements"],
    [{ name: "material-source-upload", materialId }, `/materials/${materialId}/sources/new`],
    [{ name: "material-run", materialId, runId }, materialRunPath],
    [{ name: "material-settings", materialId }, `/materials/${materialId}/settings`],
    [{ name: "material-progress", materialId, runId, structureRevision }, `${mapPath}/progress`],
    [{ name: "knowledge-map", materialId, runId, structureRevision }, mapPath],
    [{ name: "study-session", materialId, runId, structureRevision, studySessionId }, studyPath],
  ]) {
    assert.equal(routePath(route), path);
    assert.deepEqual(readRoute(path), { route, isCanonical: true });
  }
});

test("unknown paths, malformed IDs and extra segments are not canonical routes", () => {
  for (const path of [
    "/unknown",
    "/concept-cards/not-an-id",
    `/concept-cards/${materialId}/extra`,
    `/materials/${materialId}/concept-cards/review/extra`,
    `/materials/not-an-id/runs/${runId}`,
    `/materials/${materialId}/research/not-an-id`,
    `/materials/${materialId}/research/${runId}/extra`,
    `${studyPath}/extra`,
  ]) {
    // 對不到頁面時保留原網址，由「找不到」頁顯示，不導回首頁。
    assert.deepEqual(readRoute(path), { route: { name: "not-found", path }, isCanonical: false });
    assert.equal(routePath(readRoute(path).route), path);
  }
});

test("material root and trailing slashes resolve to real pages", () => {
  assert.deepEqual(readRoute(`/materials/${materialId}`), { route: { name: "material", materialId }, isCanonical: true });
  assert.deepEqual(readRoute(`/materials/${materialId}/`), { route: { name: "material", materialId }, isCanonical: false });
  assert.deepEqual(readRoute("/materials/"), { route: { name: "materials" }, isCanonical: false });
  assert.deepEqual(readRoute("/foo-bar/"), { route: { name: "not-found", path: "/foo-bar" }, isCanonical: false });
});


test("creation starts on its own page before a material is selected", () => {
  for (const [name, path] of [["podcast-new", "/podcasts/new"], ["card-set-new", "/concept-cards/new"]]) {
    assert.equal(routePath({ name }), path);
    assert.deepEqual(readRoute(path), { route: { name }, isCanonical: true });
  }
});

test("material collections and saved content preserve their scoped URLs", () => {
  for (const route of [
    { name: "material-content", materialId, kind: "podcasts" },
    { name: "material-content", materialId, kind: "concept-cards" },
    { name: "material-content", materialId, kind: "research" },
    { name: "material-content", materialId, kind: "notes" },
    { name: "research", materialId, researchId: studySessionId },
    { name: "podcast", materialId, podcastId: studySessionId },
    { name: "card-set", materialId, cardSetId: studySessionId },
    { name: "card-set-edit", materialId, cardSetId: studySessionId },
    { name: "card-review", materialId, cardSetId: studySessionId },
    // 教材內的需要加強只看這份教材的卡組。
    { name: "card-review", materialId },
  ]) {
    assert.deepEqual(readRoute(routePath(route)), { route, isCanonical: true });
  }
});
