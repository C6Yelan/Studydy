/**
 * 協調學習工作區中的概念、題組與下一步導覽。
 *
 * 主要內容：恢復工作區、選概念及作答、學習進度與歷史。
 * 關係：由 MaterialFlow 依學習路由掛載，透過 API 恢復工作區並組合題組及學習提示。
 * 流程位置：教材版本與學習會話 → 學習工作區 → 作答、回顧或前進。
 */

import { Progress } from "../../ui/Progress";
import { useStudyStart } from "./useStudyStart";
import { useContext, useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";

import { ApiClientError, errorMessage, isNotFound, type StudydyApiClient } from "../../api/client";
import { NotFoundView, materialNotFound } from "../../ui/NotFoundView";
import type {
  AssessmentSetSummary,
  AssessmentSetView,
  StudyNavigationView, KnowledgeConceptsView,
  StudyProgressView,
  StudySessionView,
} from "../../api/contracts";
import { previousPath, readRoute, routePath, writeRoute, type AppRoute } from "../../app/routes";
import { FocusModeContext } from "../../app/AppShell";
import { Icon } from "../../ui/Icon";
import { ConceptContent } from "../../ui/ConceptContent";
import { MaterialBack, useMapFocusConcept } from "../material-flow/MaterialRail";
import { StateView } from "../../ui/StateView";
import { assessmentPhase, type AssessmentPhase } from "../assessment/assessment-phase";
import { AssessmentSetPanel } from "../assessment/AssessmentSetPanel";
import { HistoryRail } from "./HistoryRail";
import "./styles.css";

type StudyData = {
  progress: StudyProgressView;
  session: StudySessionView;
  view: StudyNavigationView;
  context: KnowledgeConceptsView | null;
  assessmentSets: AssessmentSetSummary[];
  selectedSetId: string | null;
  selectedSet: AssessmentSetView | null;
};

// 概念總數、題組目標、概念狀態與目前概念的成員已由 API 回應檢查（response-validation 的 studyWorkspace）保證；
// 補強週期與先備概念不在那裡檢查，這裡補上。
function validBinding(data: StudyData): boolean {
  const concepts = new Set(data.view.concepts.map((concept) => concept.concept_id));
  return (
    data.progress.assessment_cycles.every((cycle) => concepts.has(cycle.concept_id)) &&
    data.progress.next_action.prerequisite_concept_ids.every((id) => concepts.has(id))
  );
}

/** 「繼續學習」：套用目前的下一步建議，還沒完成整段學習時開始下一個概念的題組，成功後交給 onMoved 換頁。 */
function useContinueLearning(apiClient: StudydyApiClient, route: Extract<AppRoute, { name: "study-session" }>, page: { active: RefObject<boolean>; version: RefObject<number> },
  refresh: () => Promise<void>, onMoved: (nextSetId: string | null) => void) {
  const continueIntent = useRef<string | null>(null);
  const [continuing, setContinuing] = useState(false);
  const [continueError, setContinueError] = useState<string | null>(null);
  const reset = () => { setContinuing(false); setContinueError(null); };
  const start = async (guidanceRevision: string, completesSession: boolean) => {
    if (continuing) return;
    const version = page.version.current;
    setContinuing(true);
    setContinueError(null);
    try {
      await apiClient.applyGuidance(route.studySessionId, {
        schema: "guidance-apply/v1",
        guidance_revision: guidanceRevision,
      });
      if (!page.active.current || page.version.current !== version) return;
      let nextSetId: string | null = null;
      if (!completesSession) {
        if (!continueIntent.current) continueIntent.current = crypto.randomUUID();
        const started = await apiClient.startStudy(route, continueIntent.current);
        if (!page.active.current || page.version.current !== version) return;
        nextSetId = started.selected_set_id;
        continueIntent.current = null;
      }
      onMoved(nextSetId);
    } catch (error) {
      if (!page.active.current || page.version.current !== version) return;
      if (error instanceof ApiClientError && error.reasonCode === "LEARNER_GUIDANCE_STALE") {
        setContinueError("學習進度已更新，請確認最新下一步後再繼續。");
        await refresh();
      } else setContinueError(errorMessage(error));
    } finally {
      if (page.active.current && page.version.current === version) setContinuing(false);
    }
  };
  return { continuing, continueError, setContinueError, reset, start };
}

export function StudySessionPage({
  apiClient,
  route,
}: {
  apiClient: StudydyApiClient;
  route: Extract<AppRoute, { name: "study-session" }>;
}) {
  const launch = useStudyStart(apiClient, `${route.materialId}:${route.structureRevision}`);
  const [materialOpen, setMaterialOpen] = useState(() => {
    try { return localStorage.getItem("studydy.material-details-open") === "true"; } catch { return false; }
  });
  const [data, setData] = useState<StudyData | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [refreshMessage, setRefreshMessage] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  const [panelPhase, setPanelPhase] = useState<AssessmentPhase | null>(null);
  const activePage = useRef(false);
  const pageVersion = useRef(0);
  const restoredRoute = useRef<string | null>(null);
  // 進來前的頁面；直接開網址或重新整理進來時沒有，離開作答就回到這份教材的學習進度。
  const [entryPath] = useState(previousPath);
  const setFocusMode = useContext(FocusModeContext);
  const answering = !!data && (panelPhase ?? assessmentPhase(data.assessmentSets.find((group) => group.set_id === data.selectedSetId))) === "question";
  useLayoutEffect(() => { setFocusMode?.(answering); }, [setFocusMode, answering]);
  useLayoutEffect(() => () => setFocusMode?.(false), [setFocusMode]);
  // 回到地圖時聚焦剛才學習的概念（側欄的「知識地圖」與離開作答都用）。
  const focusConceptId = data?.assessmentSets.find(item => item.set_id === data.selectedSetId)?.target_concept_id
    ?? data?.progress.current_concept_id ?? null;
  useMapFocusConcept(focusConceptId);

  const load = async () => {
    const restored = await apiClient.resumeWorkspace(route);
    const next = {
      view: restored.outline,
      context: restored.context,
      session: restored.session,
      progress: restored.progress,
      assessmentSets: restored.assessment_sets,
      selectedSetId: restored.selected_set_id,
      selectedSet: restored.selected_set,
    };
    if (!validBinding(next)) throw new Error("STUDY_BINDING_MISMATCH");
    return next;
  };

  useEffect(() => {
    // 只補齊剛恢復的題組網址時保留同一份 snapshot；其他導覽仍正常重讀。
    const alreadyRestored = restoredRoute.current === routePath(route);
    restoredRoute.current = null;
    activePage.current = true;
    if (alreadyRestored) return () => { activePage.current = false; };
    let cancelled = false;
    pageVersion.current += 1;
    setPanelPhase(null);
    setData(null);
    setMessage(null);
    setRefreshMessage(null);
    resetContinue();
    void load().then(
      (next) => {
        if (cancelled) return;
        if (next.selectedSetId && !route.assessmentSetId && next.session.status !== "completed") {
          const destination = { ...route, assessmentSetId: next.selectedSetId };
          restoredRoute.current = routePath(destination);
          writeRoute(destination, true);
        }
        setData(next);
      },
      (error) => {
        if (!cancelled) { setNotFound(isNotFound(error)); setMessage(errorMessage(error)); }
      },
    );
    return () => {
      cancelled = true;
      activePage.current = false;
    };
  }, [apiClient, reload, route]);

  const refresh = async () => {
    const version = pageVersion.current;
    try {
      const next = await load();
      if (!activePage.current || pageVersion.current !== version) return;
      setData(next);
      setRefreshMessage(null);
    } catch (error) {
      if (pageVersion.current === version) setRefreshMessage(errorMessage(error));
    }
  };
  const { continuing, continueError, setContinueError, reset: resetContinue, start: continueLearning } = useContinueLearning(apiClient, route, { active: activePage, version: pageVersion }, refresh, (nextSetId) => {
    setData(null);
    setPanelPhase(null);
    writeRoute(
      {
        name: "study-session",
        materialId: route.materialId,
        runId: route.runId,
        structureRevision: route.structureRevision,
        studySessionId: route.studySessionId,
        ...(nextSetId ? { assessmentSetId: nextSetId } : {}),
      },
      true,
    );
    setReload((value) => value + 1);
  });

  const backToReview = () => writeRoute({ name: "material-progress", materialId: route.materialId, runId: route.runId, structureRevision: route.structureRevision });
  // 回到地圖時，聚焦剛才學習的概念。
  const mapFocus = (map: Extract<AppRoute, { name: "knowledge-map" }>) =>
    writeRoute(map, false, { knowledgeMap: { revision: map.structureRevision, concept: focusConceptId, detail: focusConceptId } });
  const back = () => mapFocus({ name: "knowledge-map", materialId: route.materialId, runId: route.runId, structureRevision: route.structureRevision });
  // 專注模式的「×」：回到進來的那一頁。
  const leave = () => {
    const from = entryPath ? readRoute(entryPath).route : null;
    if (!from || from.name === "not-found") backToReview();
    else if (from.name === "knowledge-map") mapFocus(from);
    else writeRoute(from);
  };

  if (notFound && message) return <NotFoundView title="找不到這段學習紀錄" description="這段學習紀錄可能已被刪除，或不屬於目前登入的帳號。" back={materialNotFound.back} />;
  if (message)
    return (
      <StateView
        action={
          <>
            <button
              className="primary-button"
              type="button"
              onClick={() => setReload((value) => value + 1)}
            >
              <Icon name="refresh" />
              重新讀取
            </button>
            <button
              className="secondary-button"
              type="button"
              onClick={backToReview}
            >
              返回學習進度
            </button>
          </>
        }
        description={message}
        image="/assets/studydy/failure-confused.png"
        title="無法開啟學習進度"
        tone="failure"
      />
    );
  if (!data)
    return (
      <StateView
        description="正在復原教材結構與學習進度狀態。"
        live
        skeleton="page"
        title="正在讀取學習進度"
        tone="loading"
      />
    );

  const completed = data.session.status === "completed";
  const historySets = data.assessmentSets.filter(
    (group) => group.published_count > 0 || ["completed", "cancelled"].includes(group.status),
  );
  const selectedSet = data.assessmentSets.find((group) => group.set_id === data.selectedSetId);
  const history = historySets.length > 0 && <HistoryRail
    sets={historySets}
    selectedSetId={data.selectedSetId}
    conceptLabel={(id) => data.view.concepts.find(concept => concept.concept_id === id)?.label ?? "觀念"}
    onSelect={(setId) => { setContinueError(null); writeRoute({ ...route, assessmentSetId: setId }); }}
  />;
  // 歷史題組顯示該題組的觀念；繼續學習仍依目前進度判斷。
  const visibleConceptId = route.assessmentSetId
    ? selectedSet?.target_concept_id
    : data.progress.current_concept_id;
  const visibleConcept = data.context?.concepts.find(
    (concept) => concept.concept_id === visibleConceptId,
  );
  if (!visibleConcept)
    return (
      <StateView
        action={
          <button className="secondary-button" type="button" onClick={backToReview}>
            返回學習進度
          </button>
        }
        description="目前沒有可安全顯示的教材概念。"
        image="/assets/studydy/empty-disappointed.png"
        title="目前沒有學習內容"
        tone="empty"
      />
    );

  const conceptState = data.progress.concept_states.find(state => state.concept_id === visibleConceptId);
  const noAssessment = conceptState?.assessable_claim_ids?.length === 0;
  const initialSetPhase = assessmentPhase(selectedSet);
  const layoutMode = panelPhase ?? initialSetPhase;
  const preparing = layoutMode === "preparing" || layoutMode === "intervention";
  const currentCycle = data.progress.assessment_cycles.find(
    (item) => item.concept_id === data.progress.current_concept_id,
  );
  const inheritedCheck = !selectedSet && currentCycle?.inherited_from ? currentCycle : null;
  const showMaterial = !preparing && layoutMode !== "question" && layoutMode !== "result";
  const nextAction = data.progress.next_action;
  const completesSession = nextAction.action === "complete";
  const nextConcept =
    nextAction.action === "advance"
      ? data.view.concepts.find((item) => item.concept_id === nextAction.target_concept_id)
      : undefined;
  const currentResult =
    !completed &&
    !refreshMessage &&
    (noAssessment || (layoutMode === "result" && selectedSet?.status === "completed") || inheritedCheck) &&
    !currentCycle?.active_set_id &&
    (noAssessment || conceptState?.status === "completed" || (currentCycle && ["passed", "incomplete"].includes(currentCycle.outcome)));
  const canContinue =
    currentResult &&
    (nextConcept || completesSession) &&
    !data.assessmentSets.some(
      (item) =>
        ["preparing", "partial_ready", "ready", "in_progress"].includes(item.status) &&
        (completesSession || item.target_concept_id === data.progress.current_concept_id),
    );
  const continuation = canContinue
    ? {
        busy: continuing,
        onContinue: () => continueLearning(data.progress.guidance_revision, completesSession),
        label: completesSession
          ? continuing
            ? "正在完成…"
            : "完成本次學習"
          : continuing
            ? "正在前往下一個觀念…"
            : "繼續下一個概念",
      }
    : undefined;
  const position = data.view.initial_learning_path.find(
    (step) => step.concept_id === visibleConcept.concept_id,
  )?.position;
  const materialCard = (
    <article className="surface current-concept-card" aria-labelledby="study-content-title">
      <p className="eyebrow">教材重點</p>
      <h2 id="study-content-title">{visibleConcept.label}</h2>
      <ConceptContent claims={visibleConcept.claims} apiClient={apiClient} sourceResolver={data.view.source_resolver} />
    </article>
  );
  return (
    <section className="study-session-page">
      {layoutMode === "question" ? <h1 className="sr-only">學習作答</h1> : <><MaterialBack label="返回學習進度" onClick={backToReview} /><header className="study-header question-session-header">
        <div>
          <h1>{completed ? "本次學習已結束" : visibleConcept.label}</h1>
          <p className="study-header-meta">
            {position !== undefined && <span className="study-position">
              <b>第 {position} / {data.view.concept_count} 個概念</b>
              <Progress className="study-position-progress" value={position} max={data.view.concept_count} aria-label="學習概念進度" />
            </span>}
            {showMaterial && <span>學習進度會自動保存。</span>}
          </p>
        </div>
      </header></>}
      {(launch.error || continueError) && (
        <div className="assessment-error" role="alert">
          {launch.error || continueError}
        </div>
      )}
      {refreshMessage && (
        <div className="assessment-error" role="alert">
          {refreshMessage}
          <button className="text-button" onClick={() => void refresh()}>
            重新讀取
          </button>
        </div>
      )}
      <div className={`study-workspace is-${layoutMode}-mode`}>
        <div className="study-main">
          <div className={`study-learning-grid is-${layoutMode}-mode is-set-mode`}>
            {showMaterial && (
              <details className="surface study-material-summary" open={materialOpen} onToggle={event => {
                const open = event.currentTarget.open; setMaterialOpen(open);
                try { localStorage.setItem("studydy.material-details-open", String(open)); } catch { /* 瀏覽器停用儲存時仍可展開。 */ }
              }}>
                <summary>教材重點與來源</summary>
                {materialCard}
              </details>
            )}
            <div className="study-current-action" id="assessment-panel">
              {completed && !data.selectedSet ? <StateView title="學習進度已保存" description="本次學習已結束，可以回到知識地圖查看進度或選擇其他概念。" tone="empty" icon="check"
                action={<button className="primary-button" onClick={back}>查看知識地圖</button>} /> : noAssessment && !currentCycle?.active_set_id ? (
                <section className="surface assessment-cycle">
                  <h2>此概念目前無法提供可靠檢測</h2>
                  <p>這是系統目前無法驗證，不代表你答錯。可以繼續學習其他概念。</p>
                  {continuation && <button className="primary-button" disabled={continuation.busy}
                    onClick={() => void continuation.onContinue()}>{continuation.label}</button>}
                </section>
              ) : inheritedCheck ? (
                <section className="surface assessment-cycle inherited-check" aria-label="承接的檢測結果">
                  <h2>已完成</h2>
                  <p>重點與來源皆未變更，已承接先前版本的完成紀錄。</p>
                  <div className="assessment-set-actions assessment-result-navigation">
                    <button className="secondary-button" onClick={() => writeRoute({
                      name: "study-session",
                      materialId: route.materialId,
                      runId: inheritedCheck.inherited_from!.run_id,
                      structureRevision: inheritedCheck.inherited_from!.knowledge_structure_revision,
                      studySessionId: inheritedCheck.inherited_from!.study_session_id,
                      assessmentSetId: inheritedCheck.diagnostic_set_id,
                    })}>查看原始結果</button>
                    {continuation && (
                      <button className="primary-button" disabled={continuation.busy}
                        onClick={() => void continuation.onContinue()}>{continuation.label}</button>
                    )}
                  </div>
                </section>
              ) : data.selectedSet && data.selectedSetId ? <AssessmentSetPanel
                apiClient={apiClient}
                materialId={route.materialId}
                studySessionId={route.studySessionId}
                selectedSetId={data.selectedSetId}
                initialSet={data.selectedSet}
                concept={visibleConcept}
                view={data.context!}
                completed={completed}
                conceptCompleted={conceptState?.status === "completed"}
                onSetSelected={(id) => writeRoute({ ...route, assessmentSetId: id })}
                onProgressChanged={refresh}
                onBackToMap={back}
                onLeave={leave}
                initialPhase={initialSetPhase}
                onPhaseChange={setPanelPhase}
                continuation={continuation}
                // 作答中用不到作答紀錄；交卷後的結果頁才在右側提供切回之前的題組。
                history={layoutMode === "question" ? undefined : history}
              /> : <StateView title="尚未開始這個概念" description="按下開始，進入這個概念的題組。" tone="empty"
                action={<button className="primary-button" disabled={launch.busy} onClick={() => void launch.start(route)}>開始學習</button>} />}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
