/**
 * 顯示教材補充研究的進度與可採用的來源。
 *
 * 主要內容：輪詢研究、候選來源勾選、匯入和管理操作。
 * 關係：由教材內容路由載入，組合 ResearchProgress 與 SourceCandidates。
 * 流程位置：研究工作 → 候選來源與使用者選擇 → 加入教材。
 */

import { LearningSteps, topicSteps } from '../../material-flow/Flow';
import './research.css';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { errorMessage, isNotFound, type StudydyApiClient } from '../../../api/client';
import { NotFoundView } from '../../../ui/NotFoundView';
import { writeRoute } from '../../../app/routes';
import { Icon } from '../../../ui/Icon';
import { StateView } from '../../../ui/StateView';
import { ResearchProgress } from './ResearchProgress';
import { SourceCandidates, sourceReasons as reasons } from './SourceCandidates';
import { researchActive, type Research, type ResearchDraft } from './research';

export function ResearchDetail({ api, materialId, researchId, draft, onDraftChange, onMaterialUpdated, backLink }: {
  api: StudydyApiClient; materialId: string; researchId: string; draft?: ResearchDraft;
  onDraftChange?: (draft: ResearchDraft) => void; onMaterialUpdated: () => void; backLink: ReactNode;
}) {
  const saved = draft?.tasks[researchId];
  const [stageRequest, setStageRequest] = useState<{ status: string; stage: number } | null>(null);
  const [view, setView] = useState<Research | null>(null), [error, setError] = useState(''), [notFound, setNotFound] = useState(false);
  const [selected, setSelected] = useState(saved?.selected ?? []);
  const [editing, setEditing] = useState(saved?.editing ?? false), [sourceQuery, setSourceQuery] = useState(saved?.sourceQuery ?? '');
  const [confirmed, setConfirmed] = useState(false), [busy, setBusy] = useState(false), [reload, setReload] = useState(0);
  const alive = useRef(false), inFlight = useRef(false), initialized = useRef(!!saved), notified = useRef<string | null>(null);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  useEffect(() => {
    if (initialized.current) onDraftChange?.({ query: draft?.query ?? '', tasks: { ...draft?.tasks, [researchId]: { selected, editing, sourceQuery } } });
  }, [selected, editing, sourceQuery, view, researchId, onDraftChange]);
  useEffect(() => {
    let stopped = false; let timer: ReturnType<typeof setTimeout>;
    setError('');
    const read = async () => {
      try {
        const result = await api.studyTools<Research>(`/v1/research/${researchId}`);
        if (stopped) return;
        if (result.research_id !== researchId || result.material_id !== materialId) { setNotFound(true); setView(null); return; }
        if (!initialized.current) { initialized.current = true; setSelected(result.selection); }
        setView(result);
        if (researchActive.has(result.status) || result.status === 'submitted' && (!result.run || ['pending', 'running'].includes(result.run.status))) timer = setTimeout(read, 2000);
      } catch (failure) { if (!stopped) { if (isNotFound(failure)) setNotFound(true); else setError(errorMessage(failure)); } }
    };
    void read(); return () => { stopped = true; clearTimeout(timer); };
  }, [api, materialId, researchId, reload]);
  useEffect(() => {
    if (view?.run_id && ['succeeded', 'partial'].includes(view.run?.status ?? '') && notified.current !== view.run_id) {
      notified.current = view.run_id; onMaterialUpdated();
    }
  }, [view, onMaterialUpdated]);
  const perform = async (operation: string, ids?: string[]) => {
    if (inFlight.current) return;
    inFlight.current = true; setBusy(true); setError('');
    try {
      const result = await api.studyTools<Research>(`/v1/research/${researchId}/${operation === 'submit' ? 'submit' : 'actions'}`,
        operation === 'submit' ? { confirmed: true } : { action: operation, ...(ids ? { selected: ids } : {}) });
      if (alive.current) { setView(result); setStageRequest(null); setConfirmed(false); setEditing(false); setReload(value => value + 1); }
    } catch (failure) { if (alive.current) setError(errorMessage(failure)); }
    finally { inFlight.current = false; if (alive.current) setBusy(false); }
  };
  const back = () => writeRoute({ name: 'material-content', materialId, kind: 'research' });
  const replan = () => {
    if(!view)return;
    onDraftChange?.({query:view.query,tasks:{...draft?.tasks,[researchId]:{selected,editing,sourceQuery}}});back();
  };
  const working = busy || !!view && researchActive.has(view.status), submitted = view?.status === 'submitted';
  const completed = ['succeeded', 'partial'].includes(view?.run?.status ?? '');
  const publishedRevision = completed ? view?.run?.output_binding?.knowledge_structure_revision : undefined;
  const selectionMatches = !!view && view.selection.length === selected.length && view.selection.every(id => selected.includes(id));
  const canConfirm = view?.status === 'ready' && !editing && selectionMatches;
  // 階段 0：還在搜尋、沒有可選來源，或失敗／取消且沒選過來源；階段 2：已送出或可確認；其餘為選取來源。
  const stillSearching = !!view?.progress && view.status === 'searching';
  const noSourceToPick = !view?.candidates.length;
  const stoppedWithoutSelection = ['failed', 'cancelled'].includes(view?.status ?? '') && !view?.selection.length;
  const currentStage = submitted || canConfirm ? 2 : stillSearching || noSourceToPick || stoppedWithoutSelection ? 0 : 1;
  const editable = !!view && ['selecting', 'ready', 'failed'].includes(view.status);
  const canNavigate = [editable, editable && !!view?.candidates.length, view?.status === 'ready' && selectionMatches];
  // 切換只檢視已可用的階段；後端狀態變更時回到實際工作階段。
  const stage = stageRequest && stageRequest.status === view?.status && canNavigate[stageRequest.stage] ? stageRequest.stage : currentStage;
  const navigate = (next: number) => {
    if (!view || busy || !canNavigate[next] || next === stage) return;
    setStageRequest({ status: view.status, stage: next }); setConfirmed(false);
    if (next === 1 && view.status === 'ready') setEditing(true);
    if (next === 2) setEditing(false);
  };
  const readOnly = stage !== 1 || !editable && view?.status !== 'searching';
  const onlyAcquired = stage === 2 || stage === 1 && !editable && !!view?.selection.length;
  const displayed = view?.candidates.filter(candidate => (!onlyAcquired || view.selection.includes(candidate.id))) ?? [];
  const acquiredCount = view?.candidates.filter(candidate => view.selection.includes(candidate.id) && candidate.state === 'ready').length ?? 0;
  const selectedCount = submitted || ['acquiring', 'normalizing'].includes(view?.status ?? '') ? view?.selection.length ?? 0 : selected.length;

  // 送出後的成果卡：分析進度、到地圖或教材分析頁，以及重試未完成的來源。
  const renderSubmittedResult = (view: Research) => <div className={`tool-result${completed ? ' is-complete' : ''}`}>
    <span className="tool-result-icon"><Icon name={completed ? 'check' : 'process'} size={24} /></span>
    <div><h3>{view.run?.status === 'partial' ? '補充的島嶼已經長出來了' : completed ? '補充教材已建立' : view.run?.status === 'failed' ? '教材分析尚未完成' : view.run?.status === 'cancelled' ? '教材分析已取消' : '正在建立補充教材'}</h3>
      <p>{view.run?.status === 'partial' ? '已產生補充內容，可以查看知識地圖與各項內容的原文來源。已送入教材分析，來源不可再修改。' : completed ? `已將 ${acquiredCount} 份來源加入教材，可查看更新後的知識地圖。` : '已選來源會保留。可到教材分析頁查看進度或接續處理。'}</p></div>
    {view.run_id && <button className="primary-button" onClick={() => { writeRoute(publishedRevision
      ? { name: 'knowledge-map', materialId, runId: view.run_id!, structureRevision: publishedRevision }
      : { name: 'material-run', materialId, runId: view.run_id! }); }}>{publishedRevision ? '到地圖上看' : '查看教材分析'}<Icon name="chevron-right" size={16} /></button>}
    {['succeeded','partial'].includes(view.run?.status ?? '') && view.candidates.some(c => view.selection.includes(c.id) && c.state === 'failed') && <button className="secondary-button" disabled={busy} onClick={() => void perform('retry')}>重試未完成來源</button>}
  </div>;

  if (notFound) return <section className="cards-page supplementary-page research-detail">{backLink}
    <NotFoundView title="找不到這筆找資料紀錄" description="這筆查詢可能已被刪除，或不屬於這份教材。" back={null} /></section>;
  return <section className="cards-page supplementary-page research-detail">
    {backLink}
    <div className="research-panel">
      {/* 版型比照其他流程頁：標題、獨立一列的步驟條，補充範圍是可展開的卡片（平常只列主題名稱）。 */}
      <header className="research-scope-header"><h1 className="research-scope-title">{view?.approved_scope?.title ?? '找更多資料'}</h1>
        {view && <LearningSteps labels={[...topicSteps.slice(0,-1),'補充教材']} current={completed?4:currentStage===2?3:2} label="找更多資料流程"/>}
        {view && <details className="surface research-scope-card"><summary>
          <strong>本次補充範圍</strong>{view.approved_scope && <span className="research-scope-count">{view.approved_scope.topics.length} 個主題</span>}
          {view.approved_scope && <span className="research-scope-chips">{view.approved_scope.topics.map((topic,i)=><span key={i}>{topic.split('：')[0]}</span>)}</span>}</summary>
          <p className="research-scope-query">{view.query}</p>
          {view.approved_scope && <ol className="research-scope-topics">{view.approved_scope.topics.map((topic,i)=>{ const [name,...rest]=topic.split('：'); return <li key={i}>{rest.length ? <><strong>{name}</strong><span>{rest.join('：')}</span></> : topic}</li>; })}</ol>}
        </details>}
      </header>
      {!view ? <StateView title={error ? '無法讀取查詢' : '正在讀取查詢'} description={error || '正在載入來源與處理進度。'} tone={error ? 'failure' : 'loading'} live={!error} skeleton="page"
        action={error ? <button type="button" className="secondary-button" onClick={() => setReload(value => value + 1)}>重新讀取</button> : undefined}/> : <>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="research-workspace">
          {submitted && view.run?.status !== 'partial' && <p className="research-submitted-note">已送入教材分析，來源不可再修改。</p>}
          <section id="research-stage-content" className="surface research-detail-body tool-stage" aria-label="查詢來源與進度">
      {view.error_code && <p className="tool-notice">{reasons[view.error_code] ?? '處理未完成，已保存取得的結果。'}</p>}
      {view.is_current_revision === false && !submitted && <p className="tool-notice">教材已更新，這次搜尋不能直接加入舊版本。請以目前教材重新搜尋。</p>}
      {stage === 2 && submitted && renderSubmittedResult(view)}
      {view.progress && stage !== 2 && <ResearchProgress progress={view.progress} running={view.status === 'searching'} candidates={view.candidates} />}
      {!view.progress && stage === 0 && view.status === 'searching' && <div className="tool-wait" role="status"><span className="loading-ring" /><p>正在尋找補充資料，搜尋結果會保存在這筆紀錄。</p></div>}
      {stage === 2 && canConfirm && <div className="tool-selection-heading"><h4>確認加入的來源 · {acquiredCount} 份</h4><button className="text-button" disabled={busy} onClick={() => navigate(1)}>調整來源</button></div>}
      {stage === 2 && submitted && <h4 className="tool-section-label">{completed ? '已加入的來源' : '已送出的來源'} · {acquiredCount} 份</h4>}
      {(!view.progress || view.status !== 'searching') && displayed.length > 0 && <SourceCandidates compact showAcquisitionDetails={false} candidates={displayed} selected={selected} disabled={working || !editable || stage !== 1} readOnly={readOnly} search={{value:sourceQuery,onChange:setSourceQuery}} inlineSearch onChange={ids => { setSelected(ids); setConfirmed(false); }} />}
      {!view.candidates.length && !researchActive.has(view.status) && <p className="tool-empty">{view.progress ? '可重新確認搜尋範圍後再搜尋。' : '尚未取得可用來源，可重新確認搜尋範圍後再搜尋。'}</p>}
      {stage === 2 && canConfirm && <div className="research-confirm">{acquiredCount < view.selection.length && <p>部分來源處理未完成，本次先加入已準備好的 {acquiredCount} 份；未完成紀錄會保留。</p>}<p>這些來源目前尚未納入知識地圖；確認後會開始分析。加入後會更新教材與知識地圖，<strong>無法撤回新增內容</strong>。</p><label><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} />我了解加入後不可逆</label></div>}
      {!submitted && <footer className="tool-stage-footer">
        <div className="tool-footer-secondary">
          {researchActive.has(view.status) && <button className="secondary-button" disabled={busy} onClick={() => void perform('cancel')}>{view.status==='searching'?'停止搜尋':'停止處理'}</button>}
          {view.status === 'selecting' && <button className="text-button" disabled={busy} onClick={replan}>重新確認搜尋範圍</button>}
          {['failed', 'cancelled'].includes(view.status) && <button className="secondary-button" disabled={busy} onClick={() => {
            if(view.approved_scope||view.selection.length)void perform('retry');else replan();
          }}>{view.approved_scope||view.selection.length?'重試未完成部分':'重新確認搜尋範圍'}</button>}
          {stage === 1 && editing && view.status === 'ready' && <button className="text-button" disabled={busy} onClick={() => { setSelected(view.selection); setEditing(false); setStageRequest(null); }}>取消調整</button>}
          {!researchActive.has(view.status) && <span>已選 {selected.length} 份來源</span>}
        </div>
        {stage === 0 ? canNavigate[1] && <button className="primary-button" disabled={busy} onClick={() => navigate(1)}>前往選取來源<Icon name="chevron-right" size={16}/></button>
          : stage === 2 && canConfirm ? <button className="primary-button" disabled={busy || !confirmed || view.is_current_revision === false} onClick={() => void perform('submit')}>確認加入教材<Icon name="chevron-right" size={16}/></button>
          : stage === 1 && view.status === 'ready' && selectionMatches ? <button className="primary-button" disabled={busy} onClick={() => navigate(2)}>前往加入教材<Icon name="chevron-right" size={16}/></button>
          : stage === 1 && editable && <button className="primary-button" disabled={working || !selected.length} onClick={() => void perform('acquire', selected)}>取得選取的 {selected.length} 份來源<Icon name="chevron-right" size={16}/></button>}

      </footer>}

        {!view.candidates.length && view.status === 'selecting' && <button className="secondary-button" type="button" onClick={() => {
          onDraftChange?.({ query: view.query, tasks: { ...draft?.tasks, [researchId]: { selected, editing, sourceQuery } } }); back();
        }}>調整搜尋</button>}
          </section>
        </div>
      </>}
    </div>
  </section>;
}
