/**
 * 提供整組概念卡的打包匯出入口。
 *
 * 主要內容：整組匯出格式、分批上傳卡面、失敗時清除暫存。
 * 關係：由卡組瀏覽頁掛載，使用 ExportControls、卡面工具和 API。
 * 流程位置：指定卡組版本 → 繪製及上傳卡面 → 檔案下載。
 */

import type { StudydyApiClient } from "../../api/client";
import type { CardStudyView } from "../../api/contracts";
import { ExportControls } from "./ExportControls";

// 每次向後端讀取 8 張卡；每累積 2 張卡面圖就上傳一批（PNG 很大，避免單次請求過大）。
const CARDS_PER_FETCH = 8;
const UPLOAD_BATCH_IMAGES = 2;

export function CardExports({ api, view }: { api: StudydyApiClient; view: CardStudyView }) {
  return <ExportControls label="下載整組卡片" options={[
    { value: "apkg", label: "Anki（.apkg）" }, { value: "pdf", label: "可列印 PDF" }, { value: "zip", label: "全部卡面 PNG（ZIP）" },
  ]} download={async format => {
    const { conceptCardCanvas } = await import("../concept-cards/ConceptCardArtwork");
    await document.fonts.ready;
    const base = `/v1/card-sets/${view.card_set_id}/exports`;
    const { upload_id } = await api.studyTools<{ upload_id: string }>(base, { version: view.version, format });
    const path = `${base}/${upload_id}`;
    let complete = false, received = 0;
    let images: { concept_id: string; page: number; png: string }[] = [];
    const send = async () => {
      await api.studyTools(path, { offset: received, images }, undefined, "PUT");
      received += images.length; images = [];
    };
    try {
      for (let offset = 0; offset < view.navigation.length; offset += CARDS_PER_FETCH) {
        const batch = await api.getCardBatch(view.card_set_id, view.version, offset);
        for (const card of batch.cards) {
          const pages = card.design.pages;
          for (let page = 0; page < pages.length; page++) {
            const canvas = await conceptCardCanvas(card, batch.context, pages[page], page, pages.length, api);
            images.push({ concept_id: card.concept_id, page, png: canvas.toDataURL("image/png").split(",")[1] });
            if (images.length === UPLOAD_BATCH_IMAGES) await send();
          }
        }
      }
      if (images.length) await send();
      await api.downloadExport(`${path}/download`, {});
      complete = true;
    } finally {
      // 產生卡面、上傳或下載任一步失敗時，通知伺服器清除這次尚未完成的匯出暫存。
      if (!complete) await api.studyTools(path, undefined, undefined, "DELETE").catch(() => {});
    }
  }} />;
}
