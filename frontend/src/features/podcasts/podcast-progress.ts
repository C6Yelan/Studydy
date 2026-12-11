/**
 * 找出可繼續收聽的 Podcast。
 *
 * 主要內容：讀取分集收聽紀錄、篩選仍可續聽的節目。
 * 關係：供 PodcastLibrary 與首頁捷徑使用，透過 API 讀取收聽進度。
 * 流程位置：已製作節目 → 伺服器收聽進度 → 續聽清單。
 */

import type { StudydyApiClient } from "../../api/client";
import type { PodcastSummary } from "../../api/contracts";

// 讀每個已完成節目的伺服器收聽進度，只留「有停止位置、且還沒每集聽完」的節目；單一節目讀取失敗就略過。
// （completed_episodes 是已生成的集數，不是聽完的集數，所以要讀收聽進度才知道。）
export async function unfinishedPodcastProgress(apiClient: StudydyApiClient, podcasts: PodcastSummary[]) {
  const read = await Promise.all(podcasts.filter((podcast) => podcast.status === "ready").map((podcast) =>
    apiClient.getPodcastProgress(podcast.podcast_id).then((progress) => ({ podcast, progress }), () => null)));
  return read.flatMap((item) => {
    const current = item?.progress.current;
    return item && current && item.progress.episodes.filter((episode) => episode.completed).length < item.podcast.episode_count
      ? [{ podcast: item.podcast, progress: item.progress, current }] : [];
  });
}
