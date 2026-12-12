/**
 * 提供知識地圖的概念大綱匯出。
 *
 * 主要內容：匯出選項、教材版本對應的下載請求。
 * 關係：由知識地圖使用，透過 ExportControls 呼叫 API。
 * 流程位置：教材及地圖版本 → 匯出選項 → 大綱檔案。
 */

import type { StudydyApiClient } from "../../api/client";
import type { KnowledgeOutlineView } from "../../api/contracts";
import { ExportControls } from "./ExportControls";

export function MapExports({ api, view }: { api: StudydyApiClient; view: KnowledgeOutlineView }) {
  return <ExportControls label="匯出知識地圖" triggerLabel="匯出地圖" options={[{ value: "md", label: "概念大綱 Markdown" }]}
    download={() => api.downloadExport(`/v1/materials/${view.material_id}/knowledge-structures/${view.knowledge_structure_revision}/map/export/md`)} />;
}
