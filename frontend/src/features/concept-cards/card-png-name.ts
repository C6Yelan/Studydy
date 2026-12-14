/**
 * 為卡面 PNG 匯出決定檔名。
 *
 * 主要內容：定位卡片概念名稱、清理檔名並加入卡面資訊。
 * 關係：CardSetPage 和 CardReviewPage 下載單張卡面時使用，依 CardStudyView 的導覽清單取得概念名稱。
 * 流程位置：卡組及概念 ID → 檔名整理 → PNG 下載。
 */

import type { CardStudyView } from "../../api/contracts";

// 先清理素材標題中的檔名保留字元，才能沿用使用者設定的教材與概念名稱。
const fileName = (text: string) => text.replace(/[<>:"/\\|?*\u0000-\u001f]/g, "").replace(/^[ .]+|[ .]+$/g, "");

/** 單張 PNG 檔名：教材名稱-卡片編號-概念名稱（多頁卡面再加頁碼）。 */
export async function cardPngName(view: CardStudyView, conceptId: string, pageIndex: number, count: number): Promise<string> {
  const index = view.navigation.findIndex(entry => entry.concept_id === conceptId);
  if (index < 0) throw new Error("找不到這張卡片，請重新開啟卡組。");
  const material = fileName(view.material_name.replace(/\.(pdf|pptx?|docx?|png|jpe?g|mp3|m4a|wav|mp4)$/i, "")) || "概念卡";
  const stem = `${material}-${String(index + 1).padStart(2, "0")}-${fileName(view.navigation[index].label) || "概念卡"}`;
  return count === 1 ? `${stem}.png` : `${stem}-${pageIndex + 1}.png`;
}
