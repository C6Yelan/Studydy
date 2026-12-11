/**
 * 整理原文來源清單與引用格式。
 *
 * 主要內容：來源分組、引用編號區間、媒體時間格式。
 * 關係：供 SourceButton 和 SourcePanel 共用。
 * 流程位置：Evidence 與引用編號 → 分組及格式化 → 原文入口。
 */

import type { EvidenceView } from "../api/contracts";

type SourceLink<T = EvidenceView> = T & { citation_count: number; references: T[] };

export function sourceLinks<T extends Pick<EvidenceView, "evidence_id" | "page" | "normalized_page" | "source_id" | "source_name"> & {quote?: string}>(evidence: T[]): SourceLink<T>[] {
  // 僅合併同教材同 PDF 頁的入口，保留代表 Evidence 供 resolver 回查；不修改 Evidence。
  const links = new Map<string, SourceLink<T>>();
  for (const item of evidence) {
    const key = JSON.stringify([
      item.source_id
        ? ["id", item.source_id]
        : item.source_name
          ? ["name", item.source_name]
          : ["evidence", item.evidence_id],
      item.normalized_page ?? item.page,
    ]);
    const link = links.get(key);
    if (link) {
      link.citation_count++;
      if (!link.references.some(reference => reference.evidence_id === item.evidence_id && reference.quote === item.quote))
        link.references.push(item);
    } else links.set(key, {...item, citation_count: 1, references: [item]});
  }
  return [...links.values()];
}

export function citationNumberRanges(numbers: number[]): string {
  const ranges: string[] = [];
  for (let index = 0; index < numbers.length; index++) {
    const first = numbers[index];
    while (index + 1 < numbers.length && numbers[index + 1] === numbers[index] + 1) index++;
    ranges.push(first === numbers[index] ? String(first) : `${first}–${numbers[index]}`);
  }
  return ranges.join("、");
}

export function formatSourceTime(seconds: number): string {
  const whole = Math.floor(seconds);
  const hours = Math.floor(whole / 3600);
  const rest = `${String(Math.floor((whole % 3600) / 60)).padStart(2, "0")}:${String(whole % 60).padStart(2, "0")}`;
  return hours ? `${hours}:${rest}` : rest;
}
