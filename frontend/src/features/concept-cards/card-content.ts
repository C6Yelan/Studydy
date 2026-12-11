/**
 * 為概念卡組織有來源的重點文字與引文。
 *
 * 主要內容：重點原文空白、分組 Evidence、關係來源整理。
 * 關係：供 Flashcard 和卡面工具使用，資料來自綁定的概念與引用。
 * 流程位置：卡片和概念 → 整理文字及來源 → 卡片詳情。
 */

import type { ConceptCard, EvidenceView, ConceptCardContext } from "../../api/contracts";
import { claimText } from "../../ui/claim-text.ts";
import { cardRelations, hasCardEvidence } from "./card-relation.ts";
import { textUnits } from "./card-text.ts";

type Claim = ConceptCard["claims"][number];

const normalize = (text: string) => text.replace(/\s+/gu, " ").trim();
const escapePattern = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

// 只有合併後字面完全相同時，才恢復來源區塊的換行；不靠猜測補欄名或內容。
export function cardSourceText(claim: Claim) {
  const text = claimText(claim);
  if (text.includes("\n")) return text;
  const evidence = claim.evidence.filter(hasCardEvidence);
  const joined = evidence.map(e => e.quote.trim()).join("\n");
  return evidence.length > 1 && normalize(joined) === normalize(text) ? joined : text;
}

const sourceLines = (claim: Claim) => cardSourceText(claim).split("\n").map(s => s.trim()).filter(Boolean);

// 以下四個函式只判斷這則重點是否已有適合自己呈現的版面（序列、表格、欄位、組成）；
// 有的話，卡片來源就不再附上群組引用。
function isSequence(claim: Claim) {
  const lines = sourceLines(claim);
  const starts = lines.flatMap((line, index) => {
    const match = line.match(/^(\d+)\s+(\S+)\s*→\s*(\S+)$/u);
    return match ? [{ index, ordinal: Number(match[1]), from: match[2], to: match[3] }] : [];
  });
  if (starts.length < 2 || starts.length > 4 || !starts.every((s, i) => s.ordinal === i + 1)) return false;
  const endpoints = new Set(starts.flatMap(s => [s.from, s.to]));
  if (endpoints.size !== 2 || starts.some(s => s.from === s.to)) return false;
  const columns = starts[1].index - starts[0].index - 1;
  if (columns < 1 || columns > 5 || starts.some((s, i) => i < starts.length - 1 && starts[i + 1].index - s.index - 1 !== columns)) return false;
  const steps = starts.map(s => lines.slice(s.index + 1, s.index + 1 + columns));
  if (steps.some(values => values.length !== columns || textUnits(values.join("  ")) > 65)) return false;
  const notes = lines.slice(starts.at(-1)!.index + 1 + columns);
  return !(notes.length && /^[\d\s—+.-]+$/u.test(notes[0]));
}

function isClaimTable(claim: Claim) {
  const lines = sourceLines(claim);
  const codes = lines.flatMap((line, index) => /^\d+x{1,3}(?:\b|\s|[，,])/i.test(line) ? [index] : []);
  if (codes.length >= 2 && codes.length <= 6
    && codes.every((start, i) => lines.slice(start + 1, codes[i + 1] ?? lines.length).length > 0)) return true;
  const pairs = lines.map(line => line.match(/^([A-Za-z][A-Za-z0-9_-]*(?: [A-Za-z]+)?):[ \t]*(.+)$/));
  return pairs.length >= 3 && pairs.length <= 8 && pairs.every(Boolean);
}

function isFields(claim: Claim) {
  const lines = sourceLines(claim);
  if (lines.length !== 2 || !/\s\|\s/u.test(lines.at(-1)!)) return false;
  const fields = lines.at(-1)!.split("|").map(s => s.trim());
  return fields.length >= 2 && fields.length <= 5 && fields.every(s => s && textUnits(s) <= 32);
}

function isComposition(claim: Claim, card: ConceptCard) {
  const composition = claimText(claim).match(/^(.+?)與(.+?)(?:可)?共同(?:構成|組成|描述)(.+)$/u);
  return !!composition && !/不能|不會|無法|沒有|並非|不是/u.test(claimText(claim)) && composition[3].includes(card.label)
    && [composition[1], composition[2]].every(s => textUnits(s) <= 32);
}

// 只有「部分／用途」群組版面才會把相關概念的來源併進卡片來源；回傳這些來源，順序與群組版面一致。
// 這則卡片的重點已有自己的版面或內容較多時，不附群組引用，回傳空陣列。
export function cardGroupEvidence(card: ConceptCard, structure: ConceptCardContext): EvidenceView[] {
  const claims = card.claims.filter(c => claimText(c).trim());
  for (const claim of claims) {
    if (!claim.evidence.some(hasCardEvidence)) continue;
    if (isSequence(claim) && claim === claims[0]) return [];
    if (isClaimTable(claim) || isFields(claim) || isComposition(claim, card)) return [];
  }
  // 多列來源本身已有欄位結構，依原順序呈現；不補層號或推導傳輸方向。
  const rowCount = claims.filter(claim => {
    if (!claim.evidence.some(hasCardEvidence)) return false;
    const lines = sourceLines(claim);
    return lines.length >= 2 && lines.length <= 4 && textUnits(lines[0]) <= 24 && !/[。！？]/u.test(lines[0]);
  }).length;
  if (rowCount >= 3 && rowCount <= 6) return [];

  const incoming = cardRelations(card, structure).filter(r => r.target.concept_id === card.concept_id);
  const distinct = (items: typeof incoming) => [...new Map(items.map(r => [r.source.concept_id, r])).values()];
  const parts = distinct(incoming.filter(r => r.relation.type === "part_of" && r.presentation !== "association"));
  const applications = distinct(incoming.filter(r => r.relation.type === "application"));
  // 總覽已有多則重點時，先保留本身的內容，避免用途範例搶走主圖。
  if (parts.length < 2 && applications.length >= 2 && claims.length > 3) return [];
  // 同一用途有多個來源概念時一併呈現，不任意只挑一個；不混成實體組件。
  const unique = parts.length >= 2 ? parts : applications;
  if (unique.length < 2 || unique.length > 8) return [];
  const items = unique.map(r => {
    const pattern = new RegExp(`(?:^|\\s)([1-9]|1[0-2])\\s+${escapePattern(r.source.label)}(?:\\s|$)`, "u");
    const numberedClaim = r.source.claims.find(c => c.evidence.some(e => hasCardEvidence(e) && pattern.test(e.quote)));
    const claim = numberedClaim ?? r.source.claims.find(c => c.evidence.some(hasCardEvidence));
    const text = claim ? cardSourceText(claim) : "";
    const ordinalText = numberedClaim ? text.match(pattern)?.[1] : undefined;
    const ordinal = ordinalText ? Number(ordinalText) : undefined;
    const range = text.match(/^(\d+)\s*[–—-]\s*(\d+)(?:\s|[是為])/u);
    const rangeStart = range && Number.isSafeInteger(Number(range[1])) ? Number(range[1]) : undefined;
    return { label: r.source.label, ordinal, rangeStart, evidence: [...r.evidence, ...(claim?.evidence.filter(hasCardEvidence) ?? [])] };
  });
  const ordered = items.every(item => item.ordinal !== undefined && item.label.endsWith("層")) && new Set(items.map(i => i.ordinal)).size === items.length;
  if (ordered) items.sort((a, b) => b.ordinal! - a.ordinal!);
  else if (items.every(item => item.rangeStart !== undefined)) items.sort((a, b) => a.rangeStart! - b.rangeStart!);
  return items.flatMap(item => item.evidence);
}
