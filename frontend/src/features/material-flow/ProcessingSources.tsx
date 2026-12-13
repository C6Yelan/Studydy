/**
 * 列出一次教材處理使用的來源。
 *
 * 主要內容：本次新增與沿用的來源、來源摘要。
 * 關係：由 ProcessingProgress 及 RunView 使用，讀取執行工作保存的輸入摘要。
 * 流程位置：教材執行摘要 → 來源項目 → 進度及結果畫面。
 */

import type { MaterialProcessingRunView } from "../../api/contracts";

export function ProcessingSources({ run }: { run: MaterialProcessingRunView }) {
  if (run.base_revision) return run.added_sources && <div className="processing-sources">
    <p>本次新增 {run.added_sources.length} 份來源：{run.added_sources.map(source => source.display_name).join("、")}</p>
    {run.existing_source_count !== undefined && <p>並與既有 {run.existing_source_count} 份來源整合</p>}
  </div>;
  return run.source_names && <details className="processing-sources">
    <summary>本次分析 {run.source_names.length} 份來源</summary>
    <ol>{run.source_names.map((name, index) => <li key={index}>{name}</li>)}</ol>
  </details>;
}
