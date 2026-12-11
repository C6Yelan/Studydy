/**
 * 整理可在概念卡呈現的有來源關係。
 *
 * 主要內容：建立原文來源索引、關係文字與方向、按卡片範圍取出可用關係。
 * 關係：供卡面與 Flashcard 使用，資料來自知識地圖的關係和 Evidence。
 * 流程位置：卡片概念及關係 → 來源核對 → 卡片關係呈現。
 */

import type { ConceptCard, EvidenceView, ConceptCardContext, RelationType } from "../../api/contracts";
import { textUnits } from "./card-text.ts";

export function hasCardEvidence(evidence: EvidenceView) {
  return !!evidence.quote.trim();
}

const sourceIndexes = new WeakMap<ConceptCardContext["concepts"], {
  concepts: Map<string, ConceptCardContext["concepts"][number]>;
  evidence: Map<string, EvidenceView>;
}>();

// 同一不可變教材版本共用來源索引；續圖僅改變關係選取，不重掃整份教材。
export function cardSourceIndex(structure: ConceptCardContext) {
  let index = sourceIndexes.get(structure.concepts);
  if (!index) {
    index = {
      concepts: new Map(structure.concepts.map(concept => [concept.concept_id, concept])),
      evidence: new Map(structure.concepts.flatMap(c => c.claims.flatMap(claim => claim.evidence)).map(e => [e.evidence_id, e])),
    };
    for (const evidence of structure.relation_evidence ?? []) index.evidence.set(evidence.evidence_id, evidence);
    sourceIndexes.set(structure.concepts, index);
  }
  return index;
}

const typeOrder: Record<RelationType, number> = { part_of: 0, example: 1, application: 2, contrast: 3, prerequisite: 4 };

// 不改寫已保存的關係；明確與說明相反的方向退出圖卡，留在待確認區。
// 關係說明若明確把整體與部分寫反，就不放進卡面，以免讀者學到相反的關係。
function contradictsPartDirection(reason: string, source: string, target: string) {
  const text = reason.normalize("NFKC").toLowerCase();
  const part = source.normalize("NFKC").toLowerCase(), whole = target.normalize("NFKC").toLowerCase();
  if (/不是|並非|不屬於/u.test(text) && text.includes(part) && text.includes(whole)) return true;
  const composition = text.match(/(.+?)(?:共同)?(?:構成|組成|组成|形成)(.+)/u);
  if (composition && composition[1].includes(whole) && !composition[1].includes(part) && composition[2].includes(part)) return true;
  const inclusion = text.match(/(.+?)(?:包含|包括)(.+)/u);
  return !!inclusion && inclusion[1].trim() === part && inclusion[2].includes(whole);
}

export function relationPresentation(reason: string, type: RelationType) {
  if (type === "application") return "association";
  if (type !== "part_of") return type;
  if (/組成部分|一部分|承載的內容|層之一|表頭中的欄位/u.test(reason)) return "part_of";
  if (/一種|一個區間|種類|類型|方式|形式|釋義|涵義|媒介之一/u.test(reason)) return "classification";
  return "association";
}

export function cardRelations(card: ConceptCard, structure: ConceptCardContext) {
  if (!structure.relations.length) return [];
  const { concepts, evidence } = cardSourceIndex(structure);
  return structure.relations.flatMap(relation => {
    if (relation.source_concept_id !== card.concept_id && relation.target_concept_id !== card.concept_id) return [];
    if (relation.source_concept_id === relation.target_concept_id || !relation.learner_reason.trim()) return [];
    const source = concepts.get(relation.source_concept_id);
    const target = concepts.get(relation.target_concept_id);
    if (!source || !target || !relation.evidence_refs.length || !relation.evidence_refs.every(id => evidence.has(id) && hasCardEvidence(evidence.get(id)!))) return [];
    if (relation.type === "part_of" && contradictsPartDirection(relation.learner_reason, source.label, target.label)) return [];
    return [{ relation, source, target, presentation: relationPresentation(relation.learner_reason, relation.type), evidence: relation.evidence_refs.map(id => evidence.get(id)!) }];
  }).sort((a, b) =>
    // 先列本卡作為起點的關係，再依關係類別和說明長度排序；同分用 canonical ID。
    Number(a.source.concept_id !== card.concept_id) - Number(b.source.concept_id !== card.concept_id)
    || typeOrder[a.relation.type] - typeOrder[b.relation.type]
    || textUnits(a.relation.learner_reason) - textUnits(b.relation.learner_reason)
    || (a.relation.relation_id < b.relation.relation_id ? -1 : a.relation.relation_id > b.relation.relation_id ? 1 : 0));
}
