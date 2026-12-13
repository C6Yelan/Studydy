"""由實際工作列與 provider 鎖狀態投影分集步驟，不估計排隊順序。

主要內容：
- 向本機媒體服務查詢指定工作及租約的排隊或執行狀態。
- 將分集的講稿、音訊、對齊及影片狀態轉成節目摘要中的生成步驟。
關係：podcasts 讀取節目清單與詳情時使用；voice 也用即時查詢顯示配音進度。查詢對應 ops/podcast/provider.py 的 /jobs/progress。
流程位置：已保存的分集／子工作與媒體服務當下狀態 → 生成步驟 → 節目摘要；即時查詢也供語音問答讀取。
修改時要注意：工作 ID、租約 token 與進度狀態需和 podcast_process 的回應一致。
"""
from datetime import UTC, datetime
import json
from urllib.request import urlopen

from ..errors import SourceError
from ..infra.provider_http import provider_request


def live_progress(rows):
    jobs = [{"job_id": str(identity), "job_token": str(token)} for identity, token in rows if token]
    if not jobs:
        return {}
    try:
        request = provider_request('/jobs/progress', {"jobs": jobs}, unavailable=SourceError('PODCAST_PROVIDER_UNAVAILABLE'))
        with urlopen(request, timeout=1) as response:
            result = json.load(response)
        return {(item['job_id'], item['job_token']): item for item in result['jobs']}
    except (OSError, ValueError, KeyError, TypeError, SourceError):
        # 查詢失敗就沒有即時覆寫資料，呼叫端沿用各自的狀態。
        return {}


def steps(row, children):
    live = children['live']
    scenes = {child.episode_index: child for child in children['scene_rows']}
    videos = {child.episode_index: child for child in children['video_rows']}
    current = next((i for i, episode in enumerate(row.episodes) if not episode.get('audio')), None)
    result = []
    now = datetime.now(UTC)
    for index, episode in enumerate(row.episodes):
        for step in ('script', 'audio', 'alignment', 'video'):
            if step == 'video' and not row.video_enabled and index not in videos:
                continue
            started = finished = None
            status = 'waiting'
            job_id = token = None
            if step in ('script', 'audio'):
                timing = episode.get('step_times', {}).get(step, {})
                started, finished = timing.get('started_at'), timing.get('finished_at')
                active_step = 'audio' if episode.get('script') else 'script'
                if episode.get(step):
                    status = 'completed'
                elif index == current and step == active_step:
                    # 講稿在 backend 依 runtime lock 生成；配音在 provider 排隊，實際狀態由 live progress 覆寫。
                    status = {'pending': 'queued', 'running': 'running' if step == 'script' else 'queued',
                              'failed': 'failed', 'cancelled': 'skipped'}.get(row.status, 'waiting')
                    if row.status == 'running':
                        job_id, token = row.podcast_id, row.lease_token
            else:
                child = (scenes if step == 'alignment' else videos).get(index)
                if child is not None:
                    started, finished = child.started_at, child.finished_at
                    if step == 'alignment' and child.alignment:
                        status = 'completed'
                    elif step == 'alignment' and row.status != 'ready' and child.status == 'pending':
                        status = 'waiting'
                    else:
                        status = {'pending': 'queued', 'running': 'queued', 'ready': 'completed',
                                  'failed': 'failed', 'cancelled': 'skipped', 'removed': 'skipped'}.get(child.status, 'waiting')
                    if child.status == 'running' and status != 'completed':
                        job_id = child.scene_id if step == 'alignment' else child.video_id
                        token = child.lease_token
            if job_id is not None and token is not None:
                # 用租約一起比對，避免把上一次工作仍在回報的狀態套到這次重試。
                observed = live.get((str(job_id), str(token)))
                if observed:
                    status = observed['status']
            if isinstance(started, str):
                started = datetime.fromisoformat(started)
            if isinstance(finished, str):
                finished = datetime.fromisoformat(finished)
            elapsed = ((finished or now) - started).total_seconds() if started and (finished or status in ('queued', 'running')) else None
            result.append({'episode_index': index, 'step': step, 'status': status,
                           'started_at': started, 'elapsed_seconds': max(0, elapsed) if elapsed is not None else None,
                           'queue_ahead': None})
    return result
