/**
 * 提供概念卡瀏覽器測試共用的資料、API 模擬與操作。
 *
 * 涵蓋情境：卡組與圖卡設計、來源讀取、卡片翻面及列表操作。
 * 測試環境：沿用 knowledge-map 測試輔助檔的教材與知識結構，供同目錄的概念卡管理、繪製、匯出和複習測試使用。
 */

import { createHash } from "node:crypto";
import { recordCardDrawing } from "../../fixtures/canvas-cards";
import type { CardGeneration, CardDesign, ConceptCard } from "../../../src/api/contracts";
import { expect, type Page } from "@playwright/test";
import { artifactId, materialId, runId, sessionId, structureRevision, structureView, mockKnowledgeMapApi, json } from "../../fixtures/knowledge-map";

export const cardSetId = "55555555-5555-4555-8555-555555555555";

export const mapPath = `/materials/${materialId}/runs/${runId}/knowledge-structures/${encodeURIComponent(structureRevision)}`;

export async function showCardBack(page: Page) {
  await expect(page.locator(".card-practice-face")).toBeVisible();
  const face = page.locator(".card-practice-face.is-front .card-face-flip");
  if (await face.isVisible()) await face.click();
}

export async function openSources(page: Page) {
  const ref = page.locator(".card-page-ref");
  if (await ref.getAttribute("aria-expanded") !== "true") await ref.click();
  await expect(page.getByRole("region", { name: "完整重點與來源" })).toBeVisible();
}

export async function showCardList(page: Page) {
  const list = page.getByRole("navigation", { name: "選擇概念卡" });
  await expect(list).toBeVisible();
}

export function sourceDesign(card: ConceptCard, pageBodies = [card.claims.map(claim => claim.text).join("\n")]): CardDesign {
  const sources = {
    claim_ids: card.claims.map(claim => claim.claim_id),
    relation_ids: [],
    evidence_ids: [...new Set(card.claims.flatMap(claim => claim.evidence.map(evidence => evidence.evidence_id)))],
  };
  const pages: CardDesign["pages"] = pageBodies.map(text => ({
    title: card.label, layout: "focus",
    takeaway: { text: "核對教材重點。", ...sources },
    blocks: [{ heading: "教材內容", text, icon: "book", ...sources }], links: [],
  }));
  return {
    schema: "concept-card-design/v1", revision: "card-design:sha256:" + createHash("sha256").update(JSON.stringify(pages)).digest("hex"),
    provider: { model_id: "synthetic", revision: "test", api_protocol: "test" },
    details_claim_ids: [], pages,
  };
}

export async function mockCards(page: Page, { saved = false, long = false, many = false, count = 31, withProgress = false, title = "資料結構 · 核心概念", savedCount = null as number | null } = {}) {
  await recordCardDrawing(page);
  const view = structureView();
  view.concepts[0].label = "堆疊（Stack）";
  view.concepts[0].claims[0].text = "堆疊遵循後進先出（LIFO）的原則：最後放入的元素會最先被取出。";
  view.concepts[1].label = "陣列（Array）";
  view.concepts[1].claims[0].text = "陣列將元素保存在連續的記憶體位置，可使用索引存取特定元素。";
  if (many) {
    for (let index = 2; index < count; index++) {
      const concept = structuredClone(view.concepts[0]);
      concept.concept_id = `concept:sha256:${(index + 100).toString(16).padStart(64, "0")}`;
      concept.claims[0].claim_id = `claim:sha256:${(index + 100).toString(16).padStart(64, "0")}`;
      concept.label = `概念 ${index + 1}：資料結構與記憶體管理`;
      view.concepts.push(concept);
      view.document_tree.sections[0].concept_ids.push(concept.concept_id);
      view.initial_learning_path.push({ position: index + 1, concept_id: concept.concept_id, reason: "document_order" });
    }
  }
  if (long) {
    view.status.quality = "needs_review";
    view.status.decision = "review";
    view.concepts[0].claims[0].text = "保留所有必要條件與符號。".repeat(100) + "\n最後一個條件不可遺漏：x != 0。";
  }
  await mockKnowledgeMapApi(page, view);
  const material = {
    schema: "material-library-item/v1", material_id: materialId, source_artifact_id: artifactId,
    display_name: "資料結構講義.pdf", size_bytes: 100, created_at: "2026-10-02T00:00:00Z",
    head_revision: structureRevision, latest_attempt: null, study_sessions: withProgress ? [{ study_session_id: sessionId, run_id: runId, knowledge_structure_revision: structureRevision, current_concept_id: view.concepts[0].concept_id, status: "active", started_at: "2026-10-02T00:00:00Z" }] : [],
    available_structures: [{ run_id: runId, knowledge_structure_revision: structureRevision, created_at: "2026-10-02T00:00:00Z", status: "succeeded" }],
  };
  await page.route(`**/v1/materials/${materialId}`, (route) => json(route, material));
  await page.route("**/v1/materials", (route) => json(route, { schema: "material-library/v1", materials: [material] }));
  let selection = view.concepts.map((item) => item.concept_id);
  let name = title;
  let exists = saved;
  let version = 1;
  let generation: CardGeneration | null = null;
  let designs: Record<string, CardDesign> = {};
  const designFor = (card: ConceptCard) => designs[card.concept_id] ?? sourceDesign(card,
    long && card.claims[0].text.startsWith("保留所有必要條件與符號。".repeat(2)) ? ["保留所有必要條件與符號。"] : undefined);
  const selectedCards = () => selection.map(id => view.concepts.find(card => card.concept_id === id)!);
  const readyGeneration = (): CardGeneration => ({ status: "ready", stage: "complete", completed: selection.length, total: selection.length, error_code: null, cached: 0 });
  await page.route(`**/v1/card-sets/${cardSetId}/generation`, route => json(route, generation ?? readyGeneration()));
  await page.route(`**/v1/card-sets/${cardSetId}/generation/retry`, route => {
    generation = { ...(generation ?? readyGeneration()), status: "pending", error_code: null };
    return json(route, generation);
  });
  const requests: { key: string | undefined; body: unknown }[] = [];
  const forbiddenMutations: string[] = [];
  page.on("request", (request) => {
    if (request.method() !== "GET" && request.url().includes("/study-sessions")) forbiddenMutations.push(request.url());
  });
  const summary = () => ({
    version, card_set_id: cardSetId, material_id: materialId, material_name: material.display_name,
    knowledge_structure_revision: structureRevision, name,
    card_count: !generation || generation.status === "ready" ? savedCount ?? selectedCards().reduce((count, card) => count + designFor(card).pages.length, 0) : null,
    generation: generation ?? readyGeneration(),
    created_at: "2026-10-02T00:00:00Z", is_current_revision: !long, moved_to_card_set_id: null,
  });
  const batch = (offset = 0) => {
    const selected = selection.slice(offset, offset + 8);
    const relations = view.relations.filter(r => selected.includes(r.source_concept_id) || selected.includes(r.target_concept_id));
    const ids = new Set([...selected, ...relations.flatMap(r => [r.source_concept_id, r.target_concept_id])]);
    const allEvidence = new Map(view.concepts.flatMap(c => c.claims.flatMap(claim => claim.evidence)).map(e => [e.evidence_id, e]));
    return { schema: 'card-batch/v1', card_set_id: cardSetId, version, offset, total: selection.length,
      cards: selected.map(id => { const { concept_id, label, claims } = view.concepts.find(c => c.concept_id === id)!; return { concept_id, label, claims, design: designFor({ concept_id, label, claims }) }; }),
      context: { source_resolver: decodeURIComponent(view.source_resolver), status: view.status,
        concepts: view.concepts.filter(c => ids.has(c.concept_id)), relations,
        relation_evidence: [...new Set(relations.flatMap(r => r.evidence_refs))].flatMap(id => allEvidence.has(id) ? [allEvidence.get(id)!] : []) } };
  };
  const study = () => ({ schema: 'card-study/v1', ...summary(), source_resolver: decodeURIComponent(view.source_resolver), status: view.status,
    navigation: selectedCards().map(card => ({
      concept_id: card.concept_id, label: card.label,
      page_count: !generation || generation.status === "ready" ? designFor(card).pages.length : null,
    })),
    batch: (generation ?? readyGeneration()).status === 'ready' ? batch() : null });
  await page.route(`**/v1/card-sets/${cardSetId}/study`, route => exists ? json(route, study())
    : json(route, { schema: 'api-error/v1', request_id: sessionId, reason_code: 'RESOURCE_NOT_FOUND', retryable: false, message: 'Request could not be completed.' }, 404));
  await page.route(`**/v1/card-sets/${cardSetId}/cards?*`, route => {
    const query = new URL(route.request().url()).searchParams;
    if (Number(query.get('version')) !== version) return json(route, { schema: 'api-error/v1', request_id: sessionId, reason_code: 'CARD_SET_CONFLICT', retryable: false, message: 'Request could not be completed.' }, 409);
    return json(route, batch(Number(query.get('offset'))));
  });
  await page.route(`**/v1/materials/${materialId}/card-sets`, (route) => {
    const body = route.request().postDataJSON();
    requests.push({ key: route.request().headers()["idempotency-key"], body });
    selection = body.concept_ids;
    name = body.name;
    exists = true;
    return json(route, summary(), 201);
  });
  await page.route(`**/v1/card-sets/${cardSetId}/update`, (route) => {
    const body = route.request().postDataJSON();
    if (body.expected_version !== version) return json(route, { schema: "api-error/v1", request_id: sessionId, reason_code: "CARD_SET_CONFLICT", retryable: false, message: "Request could not be completed." }, 409);
    name = body.name;
    selection = body.concept_ids ?? selection;
    version++;
    return json(route, summary());
  });
  await page.route("**/v1/card-sets", (route) => json(route, { schema: "card-set-list/v1", card_sets: exists ? [summary()] : [] }));
  await page.route(`**/v1/card-sets/${cardSetId}`, (route) => {
    if (route.request().method() === "DELETE") {
      exists = false;
      return json(route, { schema: "card-set-deleted/v1", card_set_id: cardSetId });
    }
    return route.fallback();
  });
  return { requests, forbiddenMutations, material, view, summary, study, batch, setDesigns: (value: Record<string, CardDesign>) => { designs = value; }, setGeneration: (value: CardGeneration | null) => { generation = value; } };
}
