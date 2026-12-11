import type { SourceView } from "../../src/api/contracts";

export const sourceFixtureId = (seed: number) =>
  `00000000-0000-4000-8000-${String(seed).padStart(12, "0")}`;

export function materialSources(materialId: string, sources: SourceView[]) {
  return { schema: "material-sources/v1", material_id: materialId, sources } as const;
}
