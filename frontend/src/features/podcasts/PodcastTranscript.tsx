/**
 * 把 Podcast 講稿對齊播放位置並顯示引用。
 *
 * 主要內容：分集時間軸、逐字稿列、自動定位與原文入口。
 * 關係：由 PodcastPage 使用，時間來自播放器及分集對齊資料。
 * 流程位置：講稿與分集時間軸 → 同步逐字稿 → 跳播或回查來源。
 */

import { useEffect, useRef, useState, type RefObject } from 'react';
import { ApiClientError, errorMessage, type StudydyApiClient } from '../../api/client';
import type { EvidenceView, PodcastContext, PodcastEpisode, PodcastView } from '../../api/contracts';
import { formatTime } from './PodcastPlayer';

type Timeline={schema:'podcast-transcript-timeline/v1';podcast_id:string;episode_index:number;audio_sha256:string;script_sha256:string;source_resolver:string;
  segments:{id:string;start:number;end:number;text:string;title:string;evidence:EvidenceView[];source_refs:PodcastContext['source_refs'];turns:{speaker:'host'|'guest';text:string}[]}[]};

// 先核對本集音訊與講稿身分，再核對每段的原文座標及引用，避免字幕或跳播用到其他稿件的時間。
function validTimeline(value:Timeline,view:PodcastView,index:number):boolean {
  const episode=view.episodes[index];
  if(value.schema!=='podcast-transcript-timeline/v1'||value.podcast_id!==view.podcast_id||value.episode_index!==index
    ||value.audio_sha256!==episode.audio?.sha256||(episode.script_sha256&&value.script_sha256!==episode.script_sha256)
    ||value.source_resolver!==view.source_resolver||!Array.isArray(value.segments)||!value.segments.length)return false;
  const evidence=episode.claims.flatMap(c=>c.evidence);let previous=0;
  try {
    for(const cue of value.segments) {
      if(!cue || typeof cue.id!=='string'||typeof cue.title!=='string'||typeof cue.text!=='string'
        ||!Number.isFinite(cue.start)||!Number.isFinite(cue.end)||cue.start!==previous||cue.end<=cue.start
        ||cue.end>(episode.audio?.duration_seconds??0)||!Array.isArray(cue.turns)||!cue.turns.length)return false;
      if(cue.turns.some(t=>!['host','guest'].includes(t.speaker)||typeof t.text!=='string')
        ||cue.text!==cue.turns.map(t=>t.text).join('\n'))return false;
      if(cue.evidence!==undefined && (!Array.isArray(cue.evidence)||cue.evidence.some(e=>!evidence.some(original=>
        original.evidence_id===e.evidence_id&&original.page_ref===e.page_ref&&original.page===e.page&&original.block_order===e.block_order&&original.quote===e.quote))))return false;
      if(!Array.isArray(cue.source_refs))return false;
      if(cue.source_refs.length!==cue.turns.length)return false;
      // 講稿位置採 Unicode 字元索引，核對時以相同單位切片，避免含補充平面字元的句子移位。
      for(const [i,ref] of cue.source_refs.entries()) {
        if(![ref.segment_index,ref.turn_index,ref.start,ref.end].every(Number.isInteger)||ref.segment_index<0||ref.turn_index<0||ref.start<0||ref.end<=ref.start)return false;
        const original=episode.script?.segments[ref.segment_index]?.turns[ref.turn_index];
        if(!original||ref.end>Array.from(original.text).length||original.speaker!==cue.turns[i].speaker
          ||Array.from(original.text).slice(ref.start,ref.end).join('')!==cue.turns[i].text)return false;
      }
      previous=cue.end;
    }
    return previous===episode.audio?.duration_seconds;
  }catch{return false}
}

function speakerName(episode:PodcastEpisode,speaker:'host'|'guest') {
  return episode.hosts[speaker];
}

// 播放器字幕、逐字稿與匯出入口共用頁面上的時間軸狀態，只輪詢一次。
export function usePodcastTimeline(api:StudydyApiClient,view:PodcastView|null,index:number,videoVersion:number,enabled=true){
  const episode=view?.episodes[index];
  const [timeline,setTimeline]=useState<Timeline|null>(null),[error,setError]=useState('');
  useEffect(()=>{
    let cancelled=false;let timer:ReturnType<typeof setTimeout>|undefined;setTimeline(null);setError('');
    if(!enabled||!view||!episode?.audio)return;
    const read=()=>void api.studyTools<Timeline>(`/v1/podcasts/${view.podcast_id}/episodes/${index}/timeline`).then(value=>{
      if(cancelled)return;
      if(!validTimeline(value,view,index)){setError('時間軸與本集原稿、音訊或來源不一致。');return}
      setTimeline(value);
    },e=>{if(cancelled)return;if(e instanceof ApiClientError&&e.reasonCode==='PODCAST_TIMELINE_NOT_READY')timer=setTimeout(read,2000);else setError(errorMessage(e))});
    read();return()=>{cancelled=true;clearTimeout(timer)};
  },[api,view?.podcast_id,index,episode?.audio?.sha256,episode?.script_sha256,view?.source_resolver,videoVersion,enabled]);
  const current=enabled&&timeline&&timeline.podcast_id===view?.podcast_id&&timeline.episode_index===index?timeline:null;
  return {timeline:current,error};
}

export function PodcastTranscript({view,index,media,active,timelineState}:{
  view:PodcastView;index:number;media:RefObject<HTMLMediaElement|null>;active:boolean;timelineState:ReturnType<typeof usePodcastTimeline>;
}){
  const episode=view.episodes[index];
  const {timeline:current,error}=timelineState;
  const [clock,setClock]=useState({index:-1,ready:false,playing:false});
  const list=useRef<HTMLOListElement>(null);
  useEffect(() => { const panel = list.current?.closest<HTMLElement>(".podcast-content-panel"); if (panel) panel.scrollTop = 0; }, [index]);
  useEffect(()=>{
    if(!active||!current)return;
    let raf=0;
    const tick=()=>{
      const element=media.current;
      const next={index:current.segments.findIndex(s=>s.start<=(element?.currentTime??0)&&(element?.currentTime??0)<s.end),ready:!!element&&element.readyState>0,playing:!!element&&!element.paused};
      setClock(p=>p.index===next.index&&p.ready===next.ready&&p.playing===next.playing?p:next);
      raf=requestAnimationFrame(tick);
    };
    tick();return()=>cancelAnimationFrame(raf);
  },[active,current,media]);
  useEffect(()=>{
    // 只在播放中自動捲到目前段落，保留暫停時的手動閱讀位置。
    if(!clock.playing)return;
    const item=list.current?.querySelector<HTMLElement>('button[aria-current=true]'),panel=list.current?.closest<HTMLElement>('.podcast-content-panel');
    if(!item||!panel||panel.scrollHeight<=panel.clientHeight||item.contains(document.activeElement))return;
    const a=item.getBoundingClientRect(),b=panel.getBoundingClientRect();
    if(a.top<b.top||a.bottom>b.bottom)panel.scrollTop+=a.top-b.top;
  },[clock.index,clock.playing]);
  if(!episode.script)return <p className="podcast-meta-note">本集逐字稿尚未生成。</p>;
  return <>
    {!!episode.omitted_content?.length && <p className="podcast-omission-note">有一段因無法核對原文而略過。</p>}
    {error&&<p className="form-error" role="alert">{error}</p>}
    {current?<><p className="podcast-meta-note">點擊講稿可跳到對應位置。</p><ol ref={list} className="podcast-timed-transcript">{current.segments.map((s,i)=><li key={s.id}>
      <button type="button" aria-current={clock.index===i?'true':undefined} disabled={!clock.ready} onClick={()=>{if(media.current)media.current.currentTime=s.start}}>
        <time>{formatTime(s.start)}</time><span>{s.turns.map((turn,j)=><span className="transcript-turn" key={j}>
          <small>{speakerName(episode,turn.speaker)}</small><span>{turn.text}</span>
        </span>)}</span>
      </button>
    </li>)}</ol></>
      :<><p className="podcast-meta-note">時間軸尚未準備完成，可先閱讀逐字稿。</p><ol ref={list}>{episode.script.segments.map(s=><li key={s.beat_id}>
        <strong>{s.title}</strong>{s.turns.map((turn,j)=><div key={j}><span className="podcast-transcript-speaker">{speakerName(episode,turn.speaker)}</span><p>{turn.text}</p></div>)}
      </li>)}</ol></>}
  </>;
}
