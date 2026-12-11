/**
 * 在教材工具中啟動補充研究並瀏覽歷史。
 *
 * 主要內容：研究需求表單、研究清單與狀態、既有研究入口。
 * 關係：由 MaterialContent 掛載，透過教材工具 API 讀寫研究工作。
 * 流程位置：教材與研究需求 → 建立或選取研究 → 研究詳情。
 */

import './research.css';
import { InlineConfirm } from '../../../ui/InlineConfirm';
import { useCallback, useEffect, useRef, useState } from 'react';
import { errorMessage, type StudydyApiClient } from '../../../api/client';
import { routePath, writeRoute } from '../../../app/routes';
import { Icon } from '../../../ui/Icon';
import { EmptyState } from '../../../ui/EmptyState';
import type { Topic } from '../../topics/TopicPage';
import { ResearchManagement } from './ResearchManagement';
import { researchActive, researchTaskInfo, type ResearchSummary, type ResearchDraft } from './research';

export function ResearchPanel({ api, materialId, draft, onDraftChange, onMaterialUpdated }: {
  api: StudydyApiClient; materialId: string; draft?: ResearchDraft; onDraftChange?: (draft: ResearchDraft) => void;
  onMaterialUpdated: () => void;
}) {
  const [query, setQuery] = useState(draft?.query ?? ''), [list, setList] = useState<ResearchSummary[] | null>(null);
  const [scopes,setScopes]=useState<Topic[]>([]), [removingScope,setRemovingScope]=useState<string|null>(null), [confirmingScope,setConfirmingScope]=useState<string|null>(null);
  const [busy, setBusy] = useState(false), [searchError, setSearchError] = useState(''), [listError, setListError] = useState('');
  const tasks = useRef(draft?.tasks ?? {}), deleted = useRef(new Set<string>()), notified = useRef(new Set<string>());
  const alive = useRef(false), creating = useRef(false), listRead = useRef(0), heading = useRef<HTMLDivElement>(null);
  const intent = useRef<{body:string;key:string}|null>(null);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  useEffect(() => { onDraftChange?.({ query, tasks: tasks.current }); }, [query, onDraftChange]);
  const refresh = useCallback(async () => {
    const request = ++listRead.current;
    const [result,plans] = await Promise.all([api.studyTools<{ researches: ResearchSummary[] }>(`/v1/materials/${materialId}/research`),api.studyTools<{topics:Topic[]}>(`/v1/topics?material_id=${materialId}`)]);
    if (alive.current && request === listRead.current) { setScopes(plans.topics.filter(scope=>scope.status!=='approved')); setList(result.researches.filter(item => !deleted.current.has(item.research_id))); setListError(''); }
  }, [api, materialId]);
  useEffect(() => { void refresh().catch(error => { if (alive.current) setListError(errorMessage(error)); }); }, [refresh]);
  const pending = scopes.some(scope=>scope.status==='pending') || list?.some(item => researchActive.has(item.status) || item.status === 'submitted' && !['succeeded', 'partial', 'failed', 'cancelled'].includes(item.run_status ?? ''));
  useEffect(() => {
    if (!pending) return;
    let reading = false;
    const timer = setInterval(async () => {
      if (reading) return;
      reading = true;
      try { await refresh(); } catch (error) { if (alive.current) setListError(errorMessage(error)); }
      finally { reading = false; }
    }, 2000);
    return () => clearInterval(timer);
  }, [pending, refresh]);
  useEffect(() => {
    const finished = list?.filter(item => item.run_id && ['succeeded','partial'].includes(item.run_status ?? '') && !notified.current.has(item.run_id));
    if (finished?.length) { for (const item of finished) notified.current.add(item.run_id!); onMaterialUpdated(); }
  }, [list, onMaterialUpdated]);
  const search = async () => {
    if (creating.current || !query.trim()) return;
    creating.current = true; setBusy(true); setSearchError('');
    const body = JSON.stringify({request:query,material_id:materialId});
    if (intent.current?.body !== body) intent.current = {body,key:crypto.randomUUID()};
    try {
      const result = await api.studyTools<Topic>('/v1/topics', {request:query,material_id:materialId}, intent.current.key);
      if (alive.current) {
        intent.current = null;
        onDraftChange?.({query:'',tasks:tasks.current});
        writeRoute({name:'topic',topicId:result.topic_id,materialId});
      }
    } catch (error) { if (alive.current) setSearchError(errorMessage(error)); }
    finally { creating.current = false; if (alive.current) setBusy(false); }
  };
  const removeScope = async (scope: Topic) => {
    setRemovingScope(scope.topic_id); setListError('');
    try {
      await api.studyTools(`/v1/topics/${scope.topic_id}/actions`, {action:'cancel',expected_version:scope.version});
      if (alive.current) {
        ++listRead.current;
        setScopes(previous => previous.filter(item => item.topic_id !== scope.topic_id));
        heading.current?.focus();
      }
    } catch (error) { if (alive.current) setListError(errorMessage(error)); }
    finally { if (alive.current) setRemovingScope(null); }
  };
  const renderRecord = (item: ResearchSummary) => {
        const info = researchTaskInfo(item), route = {name:'research' as const,materialId,researchId:item.research_id};
        return <article className={`surface library-item research-record is-${info.tone}`} key={item.research_id} aria-label={item.query}>
          <span className={`research-status is-${info.tone}`}>{info.label}</span>
          <ResearchManagement api={api} item={item} onDeleted={() => {
            deleted.current.add(item.research_id); delete tasks.current[item.research_id];
            onDraftChange?.({query,tasks:tasks.current});
            setList(previous => previous?.filter(record => record.research_id !== item.research_id) ?? null); heading.current?.focus();
          }}/>
          <a className="research-card-link" href={routePath(route)} onClick={event => {
            if (!event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) { event.preventDefault(); writeRoute(route); }
          }}><h2 title={item.query}>{item.query}</h2></a>
          <p className="library-metadata research-record-counts">{item.run_status === 'succeeded' ? `已加入 ${item.selection.length} 份` : item.status === 'submitted' ? `已送出 ${item.selection.length} 份` : `已選 ${tasks.current[item.research_id]?.selected.length ?? item.selection.length} 份`}</p>
          <p className="research-record-description">{info.description}</p>
          {item.created_at && <time className="library-metadata" dateTime={item.created_at}>{new Date(item.created_at).toLocaleString('zh-TW',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'})} 建立</time>}
          <button className={info.tone === 'complete' ? 'secondary-button' : 'primary-button'} type="button" onClick={() => writeRoute(route)}>{info.cta}<Icon name="chevron-right" size={16}/></button>
        </article>;

  };
  return <section className="material-library is-collection supplementary-page research-library" aria-label="找更多資料查詢">
    <div className="research-panel">
      <header className="research-head">
        <div><h1>找更多資料</h1><p>先確認要查找的觀念與細節，再搜尋論文與 Wikipedia。</p></div>
        <div className="collection-summary" ref={heading} tabIndex={-1}><p>{list === null ? '正在讀取查詢…' : `已保存 ${list.length} 筆查詢`}</p></div>
      </header>
      <section className="surface research-compose" aria-labelledby="research-prompt"><h2 id="research-prompt">想補充什麼內容？</h2>
        <form onSubmit={event => { event.preventDefault(); void search(); }}><input type="search" aria-label="想多了解什麼？" placeholder="例如：想多了解 Transformer 的注意力機制如何計算" maxLength={1000} value={query} onChange={event => setQuery(event.target.value)}/>
          <button className="primary-button" type="submit" disabled={busy || !query.trim()}>{busy ? '正在建立規劃…' : '產生搜尋範圍'}<Icon name="chevron-right" size={16}/></button></form>
        {searchError && <p className="form-error" role="alert">{searchError}</p>}
      </section>
      <ol className="research-flow" aria-label="找資料的三個步驟">
        <li><b>1 說出想補充的內容</b>用一句話描述就好</li>
        <li><b>2 確認觀念與細節</b>可以增刪要查的觀念</li>
        <li><b>3 選取來源</b>挑論文或 Wikipedia 加進群島</li>
      </ol>
      {listError && <p className="form-error" role="alert">{listError}<button className="text-button" type="button" onClick={() => void refresh().catch(error => setListError(errorMessage(error)))}>重新讀取查詢</button></p>}
      {scopes.map(scope=><article className="surface research-record research-scope" key={scope.topic_id}><h2 title={scope.request}>{scope.request}</h2><p>{scope.status==='pending'?'正在整理觀念與細節，尚未搜尋。':scope.status==='failed'?'需求規劃未完成，可重試。':'待確認搜尋範圍，尚未搜尋。'}</p>{confirmingScope===scope.topic_id?<InlineConfirm message="取消這個補充規劃？不會刪除教材或其他查詢。" cancelLabel="保留" confirmLabel="取消規劃" busyLabel="正在取消…" busy={removingScope===scope.topic_id} onCancel={()=>setConfirmingScope(null)} onConfirm={()=>void removeScope(scope)}/>:<div className="tool-footer-secondary"><button className="primary-button" disabled={removingScope!==null} onClick={()=>writeRoute({name:'topic',topicId:scope.topic_id,materialId})}>查看搜尋範圍</button><button className="text-button" data-inline-confirm-trigger disabled={removingScope!==null} onClick={()=>setConfirmingScope(scope.topic_id)}>取消這個規劃</button></div>}</article>)}
      {list?.length === 0 && scopes.length===0 && <EmptyState title="還沒有補充查詢" description="在上方輸入想多了解的內容；建立查詢後，可從卡片開啟來源與處理進度。" />}
      {!!list?.length && <h2 className="research-records-title">之前找過的資料<small>{list.length} 筆</small></h2>}
      <div className="library-grid research-records" role="region" tabIndex={0} aria-label="補充搜尋紀錄">{/* 已停止的查詢與其他紀錄放在一起，只以狀態標籤區分，排在最後。 */}{list && [...list.filter(item => item.status !== 'cancelled'), ...list.filter(item => item.status === 'cancelled')].map(renderRecord)}</div>
      <p className="research-tip"><img src="/assets/studydy/brand-guide.png" alt="" />找到的資料會變成群島上的新島，地圖和題目也會跟著更新。</p>
    </div>
  </section>;
}
