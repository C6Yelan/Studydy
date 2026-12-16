/**
 * 集中定義教材工具瀏覽器測試共用的路徑與識別值。
 *
 * 涵蓋情境：教材地圖路徑和模擬回應所需的識別值。
 * 測試環境：以 knowledge-map 測試資料組成地圖路徑，供 material-sources.spec.ts、material-tools.spec.ts 與 research.spec.ts 使用。
 */

import { materialId, runId, structureRevision } from '../../fixtures/knowledge-map';

export const mapPath=`/materials/${materialId}/runs/${runId}/knowledge-structures/${encodeURIComponent(structureRevision)}`;

export const cid='55555555-5555-4555-8555-555555555555';

export const tid='66666666-6666-4666-8666-666666666666';
