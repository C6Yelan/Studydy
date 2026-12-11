/**
 * 核對卡片的文字排版和關係呈現規則。
 *
 * 主要內容：中英文斷行及公式、引文文字、關係方向及分類依據。
 * 關係：由 npm test 執行，測試卡片的文字、內容及關係工具。
 * 流程位置：卡片與來源樣本 → 版面及內容工具 → 核對呈現結果。
 */

import test from "node:test";
import assert from "node:assert/strict";
import { cardRelations, relationPresentation } from "./card-relation.ts";
import { cardGroupEvidence, cardSourceText } from "./card-content.ts";
import { wrapCardText } from "./card-text.ts";

const evidence = { evidence_id: "e", quote: "教材原文", page: 1, kind: "paragraph", source_locator: { block_id: "b" } };
function fixture(n = 1) {
  const card = { concept_id: "a", label: "概念 A", claims: Array.from({ length: n }, (_, i) => ({ claim_id: `c${i}`, text: `教材重點 ${i}`, evidence: [structuredClone(evidence)] })) };
  return { card, view: { concepts: [card, { concept_id: "b", label: "概念 B", claims: [] }], relations: [], status: { quality: "accepted", processing: "succeeded", decision: "retain" } } };
}
function relation(type, id = "r") { return { relation_id: id, type, source_concept_id: "a", target_concept_id: "b", evidence_refs: ["e"], learner_reason: type === "contrast" ? "教材對照的是取出順序。" : "教材說明兩個概念的關係。" }; }

for (const type of ["prerequisite", "part_of", "application", "example", "contrast"]) test(`${type} preserves source, target and evidence even when this card is the target`, () => {
  const { card, view } = fixture(); view.relations = [relation(type)];
  const r = cardRelations(view.concepts[1], view)[0];
  assert.equal(r.relation, view.relations[0]); assert.equal(r.source.concept_id, card.concept_id); assert.equal(r.target.concept_id, "b"); assert.equal(r.evidence[0], card.claims[0].evidence[0]);
});
test("multiple relations are deterministic under reordering, with all valid reasons available on the back", () => {
  const { card, view } = fixture(); view.relations = [relation("prerequisite", "z"), relation("part_of", "b"), relation("part_of", "a")];
  const before = cardRelations(card, view); view.relations.reverse();
  assert.deepEqual(cardRelations(card, view), before); assert.equal(before[0].relation.relation_id, "a"); assert.equal(cardRelations(card, view).length, 3);
});
test("word wrapping keeps English terms intact and reports unfit words", () => {
  assert.deepEqual(wrapCardText("中文 TCP protocol 中文", 12, s => s.length).lines, ["中文 TCP", "protocol 中文"]);
  const result = wrapCardText("TCP extraordinarilylongidentifier", 10, s => s.length);
  assert.equal(result.overflow, true); assert.deepEqual(result.lines, ["TCP"]);
});

test("Chinese closing punctuation and paired terminology stay with their words", () => {
  assert.deepEqual(wrapCardText("教材原文。", 4, s => s.length).lines, ["教材", "原文。"]);
  assert.deepEqual(wrapCardText("使用（TCP/IP）說明", 8, s => s.length).lines, ["使用", "（TCP/IP）", "說明"]);
  assert.deepEqual(wrapCardText("第一段\n\n第二段", 10, s => s.length).lines, ["第一段", "", "第二段"]);
});

function quotedCase(label, lines) {
  const { card, view } = fixture(); card.label = label;
  card.claims[0].text = lines.join(" ");
  card.claims[0].evidence = lines.map((quote, i) => ({ ...structuredClone(evidence), evidence_id: `e${i}`, quote }));
  return { card, view };
}
test("source block line breaks require an exact lexical match", () => {
  const { card } = quotedCase("來源", ["第一行", "第二行"]);
  assert.equal(cardSourceText(card.claims[0]), "第一行\n第二行");
  card.claims[0].text += " 額外說明";
  assert.equal(cardSourceText(card.claims[0]), "第一行 第二行 額外說明");
});
test("a reversed saved relation is not drawn or silently rewritten", () => {
  const { card, view } = quotedCase("通信位址", ["節點位置與端點號碼可共同描述通信位址。"]);
  view.concepts[1].label = "端點號碼";
  view.relations = [{ ...relation("part_of"), evidence_refs: ["e0"], learner_reason: "端點號碼與節點位置共同構成通信位址。" }];
  const before = structuredClone(view);
  assert.deepEqual(cardRelations(card, view), []);
  assert.deepEqual(view, before);
});
test("related layers use evidence-backed numbers and preserve their source references", () => {
  const { card, view } = fixture(); card.label = "分層示例";
  const children = [1, 2].map(n => ({ concept_id: `layer-${n}`, label: n === 1 ? "介面層" : "資料層", claims: [{ claim_id: `layer-claim-${n}`, text: `${n} ${n === 1 ? "介面層" : "資料層"} 處理本層內容。`, evidence: [{ ...structuredClone(evidence), evidence_id: `layer-evidence-${n}`, quote: `${n} ${n === 1 ? "介面層" : "資料層"}\n處理本層內容。` }] }] }));
  view.concepts = [card, ...children];
  view.relations = children.map(c => ({ ...relation("part_of", `rel-${c.concept_id}`), source_concept_id: c.concept_id, target_concept_id: card.concept_id, evidence_refs: [c.claims[0].evidence[0].evidence_id], learner_reason: `${c.label}是此模型的層之一。` }));
  const before = structuredClone(view);
  const ids = cardGroupEvidence(card, view).map(e => e.evidence_id);
  assert.equal(ids[0], "layer-evidence-2");
  assert.ok(ids.indexOf("layer-evidence-2") < ids.indexOf("layer-evidence-1"));
  assert.deepEqual(view, before);
});


test("mentioning classification does not itself establish a category relationship", () => {
  assert.equal(relationPresentation("這個規則描述數值的範圍與用途分類。", "part_of"), "association");
  assert.equal(relationPresentation("甲是乙的一種涵義。", "part_of"), "classification");
  assert.equal(relationPresentation("元件是這種方式的一部分。", "part_of"), "part_of");
});
test("explicit numeric ranges are ordered without inventing missing members", () => {
  const { card, view } = fixture(); card.label = "數值範圍";
  const children = [20, 10].map(n => ({ concept_id: `range-${n}`, label: `區間${n}`, claims: [{ claim_id: `range-claim-${n}`, text: `${n}–${n + 9} 為區間${n}。`, evidence: [{ ...structuredClone(evidence), evidence_id: `range-evidence-${n}`, quote: `${n}–${n + 9} 為區間${n}。` }] }] }));
  view.concepts = [card, ...children];
  view.relations = children.map(c => ({ ...relation("part_of", `rel-${c.concept_id}`), source_concept_id: c.concept_id, target_concept_id: card.concept_id, evidence_refs: [c.claims[0].evidence[0].evidence_id], learner_reason: `${c.label}是數值範圍中的一個區間。` }));
  const ids = cardGroupEvidence(card, view).map(e => e.evidence_id);
  assert.ok(ids.indexOf("range-evidence-10") >= 0 && ids.indexOf("range-evidence-10") < ids.indexOf("range-evidence-20"));
});


test("multiple supported applications appear together without inventing component relations", () => {
  const { card, view } = fixture(); card.label = "共同用途";
  const children = ["方案甲", "方案乙"].map((label, n) => ({ concept_id: `option-${n}`, label, claims: [{ claim_id: `option-claim-${n}`, text: `${label}用於共同用途。`, evidence: [{ ...structuredClone(evidence), evidence_id: `option-evidence-${n}`, quote: `${label}用於共同用途。` }] }] }));
  view.concepts = [card, ...children];
  view.relations = children.map(c => ({ ...relation("application", `rel-${c.concept_id}`), source_concept_id: c.concept_id, target_concept_id: card.concept_id, evidence_refs: [c.claims[0].evidence[0].evidence_id], learner_reason: `${c.label}用於共同用途。` }));
  assert.deepEqual([...new Set(cardGroupEvidence(card, view).map(e => e.evidence_id))].sort(), ["option-evidence-0", "option-evidence-1"]);
  assert.ok(view.relations.every(r => r.type === "application"));
  card.claims.push(...[1, 2, 3].map(n => ({ ...structuredClone(card.claims[0]), claim_id: `overview-${n}`, text: `總覽重點 ${n}` })));
  assert.deepEqual(cardGroupEvidence(card, view), []);
});

test("designed text wrapping retains an oversized formula and its following content", () => {
  const formula = "$\\frac{abcdefghijk}{lmnopqrstuv}$";
  const wrapped = wrapCardText(`前文 ${formula} 後文`, 8, text => text.length, true);
  assert.equal(wrapped.overflow, false);
  assert.ok(wrapped.lines.includes(formula));
  assert.ok(wrapped.lines.join("").endsWith("後文"));
});
