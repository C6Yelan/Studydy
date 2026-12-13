/**
 * 建立教材診斷與概念難度的測試回應。
 *
 * 主要內容：產生綁定教材及知識結構版本的難度和診斷資料。
 * 關係：供診斷、地圖和教材相關的 mock 測試使用。
 */

import type { ConceptDifficultyView, LearningDiagnosisView } from "../../src/api/contracts";

export function difficultyView(materialId: string, revision: string): ConceptDifficultyView {
  return { schema: "concept-difficulty/v1", material_id: materialId, knowledge_structure_revision: revision,
    mode: "structure", concepts: [] };
}

export function diagnosisView(materialId: string, revision: string): LearningDiagnosisView {
  return { schema: "learning-diagnosis/v2", material_id: materialId, knowledge_structure_revision: revision,
    source_resolver: `/v1/materials/${materialId}/knowledge-structures/${revision}/evidence`,
    scope: "material",
    strengths: [], weaknesses: [], recommendations: [] };
}
