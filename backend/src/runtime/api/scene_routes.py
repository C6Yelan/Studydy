from . import request_context
from uuid import UUID
from fastapi import HTTPException, Request, Response
from .. import podcast_scenes
from .. import podcasts
from .. import podcast_videos
from ..podcast_timeline import build_timeline, webvtt, with_source_ranges


def load_timeline(learner, identity, index, *, dsn=None):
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
    def owner(request):
        request_context.require_query(request, set())
        return request_context.trusted_learner(request, settings).learner_id

    def timeline(request, identity, index):
        return load_timeline(owner(request), identity, index, dsn=settings.dsn)

    @app.get("/v1/podcasts/{identity}/episodes/{index}/timeline")
    def read_timeline(request: Request, identity: UUID, index: int):
        return timeline(request, identity, index)

    @app.get("/v1/podcasts/{identity}/episodes/{index}/subtitles")
    def subtitles(request: Request, identity: UUID, index: int):
        return Response(
            webvtt(timeline(request, identity, index)), media_type="text/vtt"
        )
