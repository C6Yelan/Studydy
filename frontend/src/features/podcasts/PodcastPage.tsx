/**
 * 協調單一 Podcast 的製作狀態與分集播放。
 *
 * 主要內容：節目輪詢、分集選取、播放器及逐字稿、小幫手入口。
 * 關係：由 Podcast 詳情路由載入，使用進度、影片及逐字稿元件。
 * 流程位置：Podcast ID → 製作或發布內容 → 收聽、閱讀與提問。
 */

import { ListBreadcrumb } from "../../ui/Breadcrumb";
import { PodcastExports } from "../exports/PodcastExports";
import { DeleteVideoControl, usePodcastVideo } from "./PodcastVideo";
import { PodcastTranscript, usePodcastTimeline } from "./PodcastTranscript";
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";
import { errorMessage, isNotFound, type StudydyApiClient } from "../../api/client";
import { NotFoundView } from "../../ui/NotFoundView";
import type { PodcastProgressUpdate, PodcastProgressView, PodcastView } from "../../api/contracts";
import { writeRoute } from "../../app/routes";
import { StateView } from "../../ui/StateView";
import { claimText } from "../../ui/claim-text";
import { PodcastProgress } from "./PodcastProgress";
import { podcastPreviewReady } from "./PodcastLibrary";

import { PodcastPlayer, savedPosition, formatTime as duration } from "./PodcastPlayer";

/** 劇院模式時量出影片可用的高度，寫進 --podcast-video-height；layoutChanges 是會改變版面、需要重量的狀態。 */
function useTheaterHeight(workspace: RefObject<HTMLDivElement | null>, theater: boolean, layoutChanges: unknown[]) {
  useLayoutEffect(() => {
    const layout = workspace.current;
    const info = layout?.querySelector<HTMLElement>(".podcast-watch-info");
    const player = layout?.querySelector<HTMLElement>(".media-player");
    const controls = layout?.querySelector<HTMLElement>(".podcast-controls-bar");
    const screen = layout?.querySelector<HTMLElement>(".media-viewport");
    if (!layout || !info || !player || !screen || !theater) return;
    const fit = () => {
      // 劇院模式的影片高度以第一屏扣掉標題列與控制列後的剩餘高度為上限。
      const available = Math.max(0, window.innerHeight - layout.getBoundingClientRect().top - window.scrollY
        - info.getBoundingClientRect().height - (player.getBoundingClientRect().height - screen.getBoundingClientRect().height) - 16);
      layout.style.setProperty("--podcast-video-height", `${available}px`);
    };
    const observer = new ResizeObserver(fit);
    observer.observe(info);
    if (controls) observer.observe(controls);
    window.addEventListener("resize", fit);
    fit();
    return () => { observer.disconnect(); window.removeEventListener("resize", fit); };
  }, [...layoutChanges, theater]);
}

export function PodcastPage({ apiClient, podcastId, learnerId, materialId }: {
  apiClient: StudydyApiClient; podcastId: string; learnerId: string; materialId?: string;
}) {
  const storageKey = `studydy.podcast.position:${learnerId}:${podcastId}`;
  const [view, setView] = useState<PodcastView | null>(null);
  const viewRef = useRef<PodcastView | null>(null);
  viewRef.current = view;
  const [index, setIndex] = useState(() => savedPosition(storageKey).episode);
  // 雲端進度：undefined 讀取中、null 讀取失敗（改用此瀏覽器保存的位置）。
  const [progress, setProgress] = useState<PodcastProgressView | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  const [busy, setBusy] = useState(false);
  const [readingTab, setReadingTab] = useState<"chapters" | "transcript" | "highlights">("transcript");
  const [theater, setTheater] = useState(false);
  const media = useRef<HTMLMediaElement | null>(null);
  const workspace = useRef<HTMLDivElement>(null);
  const active = useRef(false), changing = useRef(false);
  const rememberPosition = useRef(true);
  const autoPlayNext = useRef(false);
  const episodeList = useRef<HTMLElement>(null);
  const videoState = usePodcastVideo(apiClient,podcastId,index,view?.status === "ready" ? view.episodes[index]?.audio?.sha256 : undefined,view?.episodes[index]?.script_sha256??undefined);
  const timelineState = usePodcastTimeline(apiClient,view,index,videoState.state?.version??0,view?.status === "ready");
  useTheaterHeight(workspace, theater, [view?.podcast_id, view?.status, videoState.state?.status, progress === undefined, index]);
  useEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const read = async () => {
      try {
        const result = await apiClient.getPodcast(podcastId);
        if (cancelled) return;
        if (!materialId) { writeRoute({ name: "podcast", podcastId, materialId: result.material_id }, true, window.history.state); return; }
        if (result.material_id !== materialId) { setNotFound(true); return; }
        setView(result); setError(null); setIndex((i) => Math.min(i, result.episodes.length - 1));
        if (result.status === "pending" || result.status === "running" || result.generation?.active) timer = setTimeout(() => void read(), 2000);
      } catch (e) { if (!cancelled) { if (isNotFound(e) && !viewRef.current) setNotFound(true); else setError(errorMessage(e)); } }
    };
    void read();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [apiClient, podcastId, materialId, reload]);
  const progressReady = view?.status === "ready";
  useEffect(() => {
    if (!progressReady) return;
    let cancelled = false;
    void (async () => {
      const value = await apiClient.getPodcastProgress(podcastId);
      if (cancelled) return;
      setProgress(value);
      if (value.current) setIndex(value.current.episode_index);
    })().catch(() => { if (!cancelled) setProgress(null); });
    return () => { cancelled = true; };
    // 只在開啟節目時讀取一次；之後以每次回報的結果更新。
  }, [apiClient, podcastId, progressReady]);
  const syncProgress = useCallback((body: PodcastProgressUpdate, keepalive: boolean) =>
    apiClient.savePodcastProgress(podcastId, body, { keepalive }).then((value) => { if (active.current) setProgress(value); }),
  [apiClient, podcastId]);
  useEffect(() => {
    const focus = () => setReload((v) => v + 1);
    window.addEventListener("focus", focus);
    return () => window.removeEventListener("focus", focus);
  }, []);
  useEffect(() => {
    // 重開末集或自動接續時，讓清單中的目前集數保持可見。
    const list = episodeList.current?.parentElement;
    const current = list?.querySelector<HTMLElement>("button[aria-current=true]");
    if (!list || !current) return;
    const item = current.getBoundingClientRect(), box = list.getBoundingClientRect();
    const top = box.top + list.clientTop, bottom = top + list.clientHeight;
    if (item.top < top) list.scrollTop += item.top - top;
    else if (item.bottom > bottom) list.scrollTop += item.bottom - bottom;
  }, [index, view?.episode_count, readingTab]);
  const act = async (action: "retry" | "cancel") => {
    if (!view || changing.current) return;
    changing.current = true; setBusy(true); setActionError(null);
    try {
      if (action === 'cancel') {
        await apiClient.deletePodcast(podcastId);
        rememberPosition.current = false;
        media.current?.pause();
        try { localStorage.removeItem(storageKey); } catch { /* 不影響伺服器刪除。 */ }
        if (active.current) writeRoute(materialId ? {name:'material-content',materialId,kind:'podcasts'} : {name:'podcasts'});
        return;
      }
      await apiClient.podcastAction(podcastId, { schema: "podcast-action/v1", action, expected_version: view.version });
      if (active.current) { setReload((v) => v + 1); }
    } catch (e) { if (active.current) { setActionError(errorMessage(e)); setReload((v) => v + 1); } }
    finally { changing.current = false; if (active.current) setBusy(false); }
  };
  const back = <ListBreadcrumb kind="podcasts" materialId={materialId}
    current={view ? `${view.name} · 第 ${index + 1} 集 · ${view.delivery === "dialogue" ? "雙人對談" : "單人解說"}` : "Podcast"} />;
  if (notFound) return <NotFoundView title="找不到這份 Podcast" description="這份 Podcast 可能已被刪除，或不屬於目前登入的帳號。"
    back={materialId ? null : { label: "回到 Podcast", route: { name: "podcasts" } }} />;
  if (error || !view) return <section className="cards-page podcast-page">{back}<StateView title={error ? "無法讀取 Podcast" : "正在讀取 Podcast"}
    description={error ?? "正在載入已保存的內容。"} tone={error ? "failure" : "loading"} live={!error} skeleton="media"
    action={error ? <button type="button" className="secondary-button" onClick={() => setReload((v) => v + 1)}>重新讀取</button> : undefined} /></section>;
  const episode = view.episodes[index];
  const previewReady = podcastPreviewReady(view);
  const groups = [...new Set(episode.claims.map(c => c.concept_id))].map(id => ({ label: episode.claims.find(c => c.concept_id === id)!.label, claims: episode.claims.filter(c => c.concept_id === id) }));
  // 章節、逐字稿、本集重點各自一個分頁；沒有影片章節時不顯示章節分頁。
  const chapters = videoState.state?.video?.pages ?? [];
  const tabs = ([['chapters', '章節'], ['transcript', '逐字稿'], ['highlights', '本集重點']] as const).filter(([tab]) => tab !== 'chapters' || chapters.length > 0);
  const metadata = <div className="podcast-watch-info">
    {/* 比照 YouTube：影片下方是本集標題，操作圖示放在標題右側。 */}
    <div className="podcast-watch-row">
    <h1 className="podcast-watch-title">{episode.title || episodeTitle(episode.claims.map(c => c.label))}</h1>
    {view.status === "ready" && <div className="podcast-watch-actions">
      {!previewReady && <label>匯出集數<select aria-label="匯出集數" value={index} onChange={e => setIndex(Number(e.target.value))}>
        {view.episodes.map((e, i) => <option key={i} value={i}>第 {i + 1} 集 · {e.title ?? ""}</option>)}
      </select></label>}
      <PodcastExports key={`export-${podcastId}-${index}`} api={apiClient} view={view} index={index}
        videoReady={videoState.state?.status === "ready"} timelineReady={!!timelineState.timeline} />
      {videoState.state?.status === "ready" && <DeleteVideoControl key={`delete-video-${podcastId}-${index}`} api={apiClient} podcastId={podcastId} index={index} onDeleted={() => { videoState.reload(); setReload((v) => v + 1); }} />}
    </div>}
    </div>
  </div>;
  return <section className="cards-page podcast-page">
    {back}

    {actionError && <p className="form-error" role="alert">{actionError}</p>}
    {!previewReady && <PodcastProgress view={view} busy={busy} onAction={action => void act(action)} />}
    {!previewReady && metadata}
    {previewReady && !videoState.state && <StateView title={videoState.error ? "無法載入影片" : "正在載入影片"} description={videoState.error || "正在確認本集影片。"} tone={videoState.error ? "failure" : "loading"} action={<button type="button" className="secondary-button" onClick={videoState.reload}>重新讀取</button>} />}
    {previewReady && !!videoState.state && progress !== undefined && <div ref={workspace} className={`podcast-watch-layout${theater ? " is-theater" : ""}`}>
        <PodcastPlayer key={`${podcastId}/${index}`} view={view} index={index} videoState={videoState} timelineReady={!!timelineState.timeline} theater={theater} onTheater={() => setTheater(v => !v)} mediaRef={media} storageKey={storageKey}
          resumeAt={progress?.episodes.find((item) => item.episode_index === index)?.position_seconds ?? null} onSync={syncProgress} settingsKey={`studydy.podcast.settings:${learnerId}`} onPrevious={() => { autoPlayNext.current = view.status === "ready"; setIndex(index - 1); }} onNext={() => { autoPlayNext.current = view.status === "ready"; setIndex(index + 1); }} rememberPosition={rememberPosition} autoPlay={autoPlayNext.current} onEnded={(autoAdvance) => {
          if (autoAdvance && index + 1 < view.episodes.length) { autoPlayNext.current = true; setIndex(index + 1); }
        }} />
      {metadata}
      <div className="podcast-companion"><div className="podcast-companion-stack">
        {/* 分集是切換集數的操作區，與本集內容分開；只有一集時不顯示。 */}
        {view.episodes.length > 1 && <section className="surface podcast-episode-panel" aria-label="分集">
      <aside ref={episodeList} className="podcast-episodes" aria-label="分集清單"><h2>分集清單</h2>{view.episodes.map((e, i) => <button type="button" key={i} aria-current={index === i ? "true" : undefined} onClick={() => { autoPlayNext.current = view.status === "ready" && !!media.current && !media.current.paused; setIndex(i); }}>
      <span className="podcast-episode-number">{String(i + 1).padStart(2, "0")}</span><span className="podcast-episode-summary"><strong title={[...new Set(e.claims.map(c => c.label))].join(" · ")}>{e.title || episodeTitle(e.claims.map(c => c.label))}</strong><small>{e.audio ? duration(e.audio.duration_seconds) : ["failed", "cancelled"].includes(view.status) ? "尚未完成" : view.episodes.findIndex(episode => !episode.audio) === i && view.status === "running" ? (e.script ? "製作音訊中" : "整理內容中") : "等待處理"}</small></span></button>)}</aside>
        </section>}
        <section className="surface podcast-reading-area" aria-label="本集內容">
          <div className="podcast-content-tabs" role="tablist" aria-label="本集內容">
            {tabs.map(([tab, label]) => <button
              key={tab} id={`podcast-${tab}-tab`} type="button" role="tab" aria-selected={readingTab === tab}
              aria-controls={`podcast-${tab}-panel`} tabIndex={readingTab === tab ? 0 : -1}
              onClick={() => setReadingTab(tab)} onKeyDown={event => {
                if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
                event.preventDefault();
                const ids = tabs.map(([id]) => id), at = ids.indexOf(tab);
                const next = event.key === 'Home' ? ids[0] : event.key === 'End' ? ids[ids.length - 1] : ids[(at + (event.key === 'ArrowRight' ? 1 : ids.length - 1)) % ids.length];
                setReadingTab(next);
                document.getElementById(`podcast-${next}-tab`)?.focus();
              }}>{label}</button>)}
          </div>
          <div id="podcast-chapters-panel" className="podcast-content-panel" role="tabpanel" aria-labelledby="podcast-chapters-tab" hidden={readingTab !== 'chapters'}>
            <nav className="podcast-chapters" aria-label="本集章節">{chapters.map((page, i) => <button type="button" key={i} title={page.title} onClick={() => { if (media.current && media.current.readyState > 0) media.current.currentTime = page.start; }}><time>{duration(page.start)}</time><span>{page.title}</span></button>)}</nav>
          </div>
          <div id="podcast-transcript-panel" className="podcast-content-panel" role="tabpanel" aria-labelledby="podcast-transcript-tab" hidden={readingTab !== 'transcript'}>
            <div className="podcast-transcript" tabIndex={0}>
              <PodcastTranscript view={view} index={index} media={media} active={readingTab === 'transcript'} timelineState={timelineState} />
            </div>
          </div>
          <div id="podcast-highlights-panel" className="podcast-content-panel" role="tabpanel" aria-labelledby="podcast-highlights-tab" hidden={readingTab !== 'highlights'}>
            <div className="podcast-highlights" key={index} tabIndex={0}>{!!episode.omitted_content?.length && <p className="podcast-omission-note">有一段因無法核對原文而略過。</p>}<header><span>{episode.claims.length} 個重點</span></header>
              {groups.map(group => <div key={group.claims[0].concept_id}>{groups.length > 1 && <h3>{group.label}</h3>}<ul>{group.claims.map(claim => <li key={claim.claim_id}><p>{claimText(claim)}</p></li>)}</ul></div>)}
            </div>
          </div>
        </section>
      </div></div>
    </div>}
    {previewReady && (!videoState.state || progress === undefined) && metadata}
  </section>;
}

// 分集沒有另外的集名：用前兩個概念當標題，其餘以「等 N 個概念」帶過，完整清單放在提示文字。
function episodeTitle(labels: string[]) {
  const unique = [...new Set(labels)];
  return unique.length <= 2 ? unique.join("、") : `${unique.slice(0, 2).join("、")} 等 ${unique.length} 個概念`;
}
