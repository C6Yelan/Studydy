/**
 * 建立教材來源清單的測試回應。
 *
 * 主要內容：從固定種子產生來源識別碼，按教材組裝來源清單。
 * 關係：供教材上傳及來源管理的 mock 回應使用。
 */

import type { SourceView } from "../../src/api/contracts";

export const sourceFixtureId = (seed: number) =>
  `00000000-0000-4000-8000-${String(seed).padStart(12, "0")}`;

export function materialSources(materialId: string, sources: SourceView[]) {
  return { schema: "material-sources/v1", material_id: materialId, sources } as const;
}
