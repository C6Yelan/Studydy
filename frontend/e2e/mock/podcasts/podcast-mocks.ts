/**
 * 提供 Podcast 管理、製作與播放測試共用的資料與 API 模擬。
 *
 * 涵蓋情境：教材與劇本、節目狀態、逐字稿時間軸和影片回應。
 * 測試環境：沿用 knowledge-map 測試資料與 silent-wav 合成音訊，供同目錄的 Podcast 管理、製作與播放測試使用。
 */

import { expect, type Page } from "@playwright/test";
import { readFileSync } from 'node:fs';
import type { PodcastClaim, PodcastScript, PodcastView } from "../../../src/api/contracts";
import { artifactId, materialId, runId, sessionId, structureRevision, structureView, mockKnowledgeMapApi, json } from "../../fixtures/knowledge-map";
import { silentWav } from '../../fixtures/silent-wav';

export const podcastId = "77777777-7777-4777-8777-777777777777";

export function beat(index: number, claim: PodcastClaim, speaker: 'host' | 'guest', text: string): PodcastScript['segments'][number] {
  return { beat_id: `beat-${index}`, title: claim.label, turns: [{ speaker, text,
    parts: [{ text, source_refs: [{ source_index: index, evidence_ids: claim.evidence.map(item => item.evidence_id) }] }],
  }] };
}

function timelineCue(segment: PodcastScript['segments'][number], index: number, id = String(index)) {
  return {
    id, start: index * 6, end: (index + 1) * 6, title: segment.title,
    text: segment.turns.map(turn => turn.text).join('\n'), evidence: [],
    turns: segment.turns.map(({ speaker, text }) => ({ speaker, text })),
    source_refs: segment.turns.map((turn, turn_index) => ({
      segment_index: index, turn_index, start: 0, end: Array.from(turn.text).length,
    })),
  };
}

export async function mockPodcasts(page: Page) {
  const structure = structureView();
  await mockKnowledgeMapApi(page, structure);
  const claims = structure.concepts.map(c => ({ ...c.claims[0], concept_id: c.concept_id, label: c.label }));
  const labels = ["TCP 連線（Connection）", "TCP 三向握手 / 確認號"];
  claims.forEach((claim, i) => { claim.label = labels[i]; claim.text = "合成測試重點，保留必要的條件與數值。".repeat(20); });
  const episode = () => ({ delivery: "solo" as const, hosts: { host: "小晴" }, claims, script: null, audio: null });
  const view: PodcastView = {
    schema: "podcast/v1", run_id:runId, podcast_id: podcastId, material_id: materialId,
    material_name: "資料結構講義.pdf", knowledge_structure_revision: structureRevision,
    name: "我的 Podcast", delivery: "solo", video_enabled: true, concept_ids: claims.map(c => c.concept_id),
    status: "running", error_code: null, version: 1, created_at: "2026-10-03T00:00:00Z",
    episode_count: 3, completed_episodes: 1, duration_seconds: null as number | null, is_current_revision: true,
    source_resolver: `/v1/materials/${materialId}/knowledge-structures/${structureRevision}/evidence`,
    source_status: structure.status, excluded_pages: [], episodes: [episode(), episode(), episode()],
  };
  const script: PodcastScript = { schema: "podcast-script/v2", provider: "synthetic", segments: claims.map((c, i) => beat(i, c, "host", "這是合成的教材講解。")) };
  view.episodes[0].script = script;
  view.episodes[0].audio = { artifact_id: artifactId, sha256: "a".repeat(64), duration_seconds: 195, provider: "synthetic" };
  let exists = true;
  let conflict = false;
  const actions: unknown[] = [];
  let deletes = 0;
  const summary = () => { const { schema, episodes, source_resolver, source_status, excluded_pages, ...rest } = view; return rest; };
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/video`, route=>json(route,{schema:'podcast-video/v1',podcast_id:podcastId,episode_index:Number(new URL(route.request().url()).pathname.split('/').at(-2)),status:'unprepared',version:0,error_code:null,video:null}));
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/timeline`,route=>json(route,{schema:'api-error/v1',request_id:sessionId,reason_code:'PODCAST_TIMELINE_NOT_READY',retryable:true,message:'Request could not be completed.'},409));
  await page.route("**/v1/podcasts", route => json(route, { schema: "podcast-list/v1", podcasts: exists ? [summary()] : [] }));
  await page.route(`**/v1/podcasts/${podcastId}`, route => {
    if (route.request().method() === "DELETE") { deletes++; exists = false; return json(route, { schema: "podcast-deleted/v1", podcast_id: podcastId }); }
    return json(route, view);
  });
  await page.route(`**/v1/podcasts/${podcastId}/actions`, route => {
    const body = route.request().postDataJSON(); actions.push(body);
    if (conflict) { conflict = false; view.version++; return json(route, { schema: "api-error/v1", request_id: sessionId, reason_code: "PODCAST_CONFLICT", retryable: false, message: "Synthetic conflict" }, 409); }
    expect(body.expected_version).toBe(view.version);
    if (body.action === "rename") view.name = body.name;
    view.version++; return json(route, summary());
  });
  const material = { schema: "material-library-item/v1", material_id: materialId, source_artifact_id: artifactId,
    display_name: view.material_name, size_bytes: 100, created_at: view.created_at, head_revision: structureRevision,
    latest_attempt: null, study_sessions: [], available_structures: [{ run_id: runId, knowledge_structure_revision: structureRevision, created_at: view.created_at, status: "succeeded" }] };
  await page.route(`**/v1/materials/${materialId}`, route => json(route, material));
  await page.route("**/v1/materials", route => json(route, { schema: "material-library/v1", materials: [material] }));
  return { view, structure, script, actions, conflict: () => { conflict = true; }, deletes: () => deletes };
}

// 合成純色MP4僅驗證播放與來源切換，不代表模型內容品質。
export async function mockEpisodeVideo(page:Page, initial:'ready'|'pending'|'failed'='ready') {
  const fixture=await mockPodcasts(page);fixture.view.status='ready';fixture.view.completed_episodes=3;
  const videoScript: PodcastScript = { ...fixture.script, segments: [
    beat(0, fixture.view.episodes[0].claims[0], 'host', '這是前半段的講解。'),
    beat(1, fixture.view.episodes[0].claims[1], 'host', '這是後半段的講解。'),
  ] };
  for(const e of fixture.view.episodes){e.script=videoScript;e.audio={...fixture.view.episodes[0].audio!,duration_seconds:12};}
  const wav = silentWav(12);
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/audio`,r=>r.fulfill({status:200,contentType:'audio/wav',body:wav}));
  const setGeneration = (ready:boolean) => { fixture.view.generation={active:!ready,preview_ready:ready,retryable_videos:initial==='failed'&&!ready,completed_videos:ready?3:1,failed_videos:initial==='failed'&&!ready?1:0,expected_videos:3}; };
  setGeneration(initial==='ready');
  let status:string=initial,version=1;
  const actions:string[]=[];
  const value=(index=0)=>({schema:'podcast-video/v1',podcast_id:podcastId,episode_index:index,status,version,error_code:status==='failed'?'VIDEO_LAYOUT_INVALID':null,
    video:status==='ready'?{audio_sha256:'a'.repeat(64),script_sha256:'c'.repeat(64),artifact_id:artifactId,sha256:'d'.repeat(64),width:1920,height:1080,fps:60,duration:12,pages:[{title:'前半說明',start:0,end:6},{title:'後半說明',start:6,end:12}]}:null});
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/video`,r=>json(r,value(Number(new URL(r.request().url()).pathname.split('/').at(-2)))));
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/video/actions`,r=>{actions.push(r.request().postDataJSON().action);status=actions.at(-1)==='cancel'?'cancelled':'pending';version++;return json(r,value())});
  const mp4=readFileSync(new URL('../../fixtures/podcast-video.mp4',import.meta.url));
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/video/media`,r=>{
    const m=r.request().headers()['range']?.match(/bytes=(\d+)-(\d*)/),start=m?Number(m[1]):0,end=m?.[2]?Math.min(Number(m[2]),mp4.length-1):mp4.length-1;
    return r.fulfill({status:m?206:200,contentType:'video/mp4',headers:{'Accept-Ranges':'bytes',...(m?{'Content-Range':`bytes ${start}-${end}/${mp4.length}`}:{})},body:mp4.subarray(start,end+1)});
  });
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/timeline`,r=>{
    const index=Number(new URL(r.request().url()).pathname.split('/').at(-2));
    return json(r,{schema:'podcast-transcript-timeline/v1',podcast_id:podcastId,episode_index:index,audio_sha256:'a'.repeat(64),script_sha256:'c'.repeat(64),source_resolver:fixture.view.source_resolver,
      segments:fixture.view.episodes[index].script!.segments.map((segment,i)=>timelineCue(segment,i, i ? 'b' : 'a'))});
  });
  await page.route(`**/v1/podcasts/${podcastId}/episodes/*/subtitles`,r=>r.fulfill({contentType:'text/vtt',body:'WEBVTT\n\n00:00:00.000 --> 00:00:06.000\n前半段\n\n00:00:06.000 --> 00:00:12.000\n後半段\n'}));
  return {fixture,actions,ready:()=>{status='ready';version++;setGeneration(true)}};
}
