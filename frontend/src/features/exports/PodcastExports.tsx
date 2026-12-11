/**
 * 依分集可用內容提供 Podcast 匯出項目。
 *
 * 主要內容：音訊與影片下載、逐字稿 Markdown、可用狀態。
 * 關係：由 Podcast 播放畫面提供分集，使用 ExportControls 執行下載。
 * 流程位置：節目分集與完成狀態 → 格式選單 → 下載。
 */

import type { StudydyApiClient } from "../../api/client";
import type { PodcastView } from "../../api/contracts";
import { ExportControls } from "./ExportControls";

export function PodcastExports({ api, view, index, videoReady, timelineReady }: {
  api: StudydyApiClient; view: PodcastView; index: number; videoReady: boolean; timelineReady: boolean;
}) {
  return <ExportControls label="匯出本集" icon="download" options={[
    { value: "mp3", label: "MP3 音檔" },
    ...(videoReady || timelineReady ? [{ value: "md", label: "逐字稿 Markdown" }] : []),
    ...(videoReady ? [{ value: "mp4", label: "MP4 影片" }] : []),
  ]} download={format => api.downloadExport(`/v1/podcasts/${view.podcast_id}/episodes/${index}/export/${format}`)} />;
}
