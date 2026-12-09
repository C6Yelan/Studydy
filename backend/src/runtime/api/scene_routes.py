"""提供 Podcast 逐字稿時間軸與字幕。

- 依分集來源決定沿用影片的時間軸，或從獨立的對齊結果建立時間軸。
- 回傳供逐字稿使用的資料及播放器讀取的 WebVTT 字幕。
關係：由 app.py 註冊，與匯出路由共用時間軸讀取，並向節目、影片及對齊服務取資料。
流程位置：分集講稿與對齊結果 → 核對來源及時間 → 逐字稿、字幕與匯出。
"""

from . import request_context
from uuid import UUID
from fastapi import HTTPException, Request, Response
from ..podcast import podcast_scenes
from ..podcast import podcasts
from ..podcast import podcast_videos
from ..podcast.podcast_timeline import build_timeline, webvtt, with_source_ranges


def load_timeline(learner, identity, index, *, dsn=None):
    # 刪除影片檔時仍會保留時間軸，讀取後須再和目前這集的來源核對。
    video = podcast_videos.timeline_manifest(
        learner, identity, index, dsn=dsn
    )
    if video is not None:
        podcast = podcasts.read_podcast(learner, identity, dsn=dsn)
        try:
            return with_source_ranges(video["timeline"], podcast["episodes"][index])
        except (ValueError, IndexError):
            raise request_context.ApiFailure("PODCAST_TIMELINE_SOURCE_MISMATCH") from None
    podcast = podcasts.read_podcast(learner, identity, dsn=dsn)
    if not 0 <= index < len(podcast["episodes"]):
        raise HTTPException(404)
    scene = podcast_scenes.read(learner, identity, dsn=dsn)["episodes"][
        index
    ]
    if scene["status"] in ("pending", "running"):
        # 音訊完成後仍要等場景對齊寫入；這段期間是可重試的處理中狀態。
        raise request_context.ApiFailure("PODCAST_TIMELINE_NOT_READY")
    if scene["status"] != "ready":
        # failed／cancelled／unprepared不會自行完成。
        raise request_context.ApiFailure("PODCAST_TIMELINE_UNAVAILABLE")
    try:
        episode = podcast["episodes"][index]
        return with_source_ranges(
            build_timeline(identity, index, episode, scene["manifest"]), episode
        )
    except ValueError:
        raise request_context.ApiFailure("PODCAST_TIMELINE_SOURCE_MISMATCH") from None


def install(app, settings):
    def timeline(request, identity, index):
        return load_timeline(request_context.owner_id(request, settings), identity, index, dsn=settings.dsn)

    @app.get("/v1/podcasts/{identity}/episodes/{index}/timeline")
    def read_timeline(request: Request, identity: UUID, index: int):
        return timeline(request, identity, index)

    @app.get("/v1/podcasts/{identity}/episodes/{index}/subtitles")
    def subtitles(request: Request, identity: UUID, index: int):
        return Response(
            webvtt(timeline(request, identity, index)), media_type="text/vtt"
        )
