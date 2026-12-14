/**
 * 決定呈現概念重點時使用的文字與空白。
 *
 * 主要內容：對照 Evidence 的原文空白、保留未能對應的重點文字。
 * 關係：由 ConceptContent 與卡面內容使用，輸入是知識地圖的 Claim。
 * 流程位置：Claim 和引用 → 空白還原 → 重點顯示。
 */

import type { KnowledgeStructureView } from "../api/contracts";

type Claim = KnowledgeStructureView["concepts"][number]["claims"][number];

// 只還原來源空白，不推測程式碼或補入 Claim 內容。
export function claimText(claim: Claim): string {
  if (claim.text.includes("\n")) return claim.text;
  const normalize = (text: string) => text.replace(/\s+/g, " ").trim();
  const quotes = [...new Set(claim.evidence.map((item) => item.quote))];
  const candidates = [...quotes, quotes.join("\n")];
  return (
    candidates.find((text) => text.includes("\n") && normalize(text) === normalize(claim.text)) ??
    claim.text
  );
}
