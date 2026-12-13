"""Podcast 管理與音訊的 HTTP 契約。

- 建立及管理節目，讀寫收聽進度。
- 核對分集狀態後串流已保存的音訊。
關係：由 app.py 註冊，節目及進度由 podcasts.py 和 podcast_progress.py 管理，音訊由 media.py 串流。
流程位置：Podcast 頁面 → 節目、進度或音訊路由 → 私有資料與播放回應。
"""

from __future__ import annotations

from uuid import UUID
from fastapi import Request
from starlette.concurrency import run_in_threadpool
from ..podcast import podcast_progress, podcasts
from ..storage.artifacts import open_verified_artifact
from . import request_context
from .media import artifact_response
from .models import (
    PodcastCreate,
    PodcastAction,
    PodcastSummary,
    PodcastView,
    PodcastListView,
    PodcastDeletedView,
    PodcastProgressUpdate,
    PodcastProgressView,
)


def install(app, settings):
    @app.post(
        "/v1/materials/{material_id}/podcasts",
        status_code=201,
        response_model=PodcastSummary,
        tags=["podcasts"],
    )
    def create_podcast_route(request: Request, material_id: UUID, body: PodcastCreate):
        owner = request_context.owner_id(request, settings)
        return podcasts.create_podcast(
            owner,
            material_id,
            body.knowledge_structure_revision,
            body.name,
            body.concept_ids,
            request_context.idempotency_key(request),
            delivery=body.delivery,
            video=body.video,
            dsn=settings.dsn,
        )

    @app.get("/v1/podcasts", response_model=PodcastListView, tags=["podcasts"])
    def list_podcasts_route(request: Request):
        return podcasts.list_podcasts(
            request_context.owner_id(request, settings),
            dsn=settings.dsn,
        )

    @app.get("/v1/podcasts/{podcast_id}", response_model=PodcastView, tags=["podcasts"])
    def read_podcast_route(request: Request, podcast_id: UUID):
        return podcasts.read_podcast(
            request_context.owner_id(request, settings),
            podcast_id,
            dsn=settings.dsn,
        )

    @app.get(
        "/v1/podcasts/{podcast_id}/progress",
        response_model=PodcastProgressView,
        tags=["podcasts"],
    )
    def read_podcast_progress_route(request: Request, podcast_id: UUID):
        return podcast_progress.read_progress(
            request_context.owner_id(request, settings),
            podcast_id,
            dsn=settings.dsn,
        )

    @app.post(
        "/v1/podcasts/{podcast_id}/progress",
        response_model=PodcastProgressView,
        tags=["podcasts"],
    )
    def save_podcast_progress_route(request: Request, podcast_id: UUID, body: PodcastProgressUpdate):
        return podcast_progress.save_progress(
            request_context.owner_id(request, settings),
            podcast_id,
            body.episode_index,
            body.position_seconds,
            body.listened_seconds,
            body.ended,
            dsn=settings.dsn,
        )

    @app.post(
        "/v1/podcasts/{podcast_id}/actions",
        response_model=PodcastSummary | PodcastDeletedView,
        tags=["podcasts"],
    )
    def podcast_action_route(request: Request, podcast_id: UUID, body: PodcastAction):
        return podcasts.change_podcast(
            request_context.owner_id(request, settings),
            podcast_id,
            body.action,
            body.expected_version,
            body.name,
            dsn=settings.dsn,
        )

    @app.delete(
        "/v1/podcasts/{podcast_id}",
        response_model=PodcastDeletedView,
        tags=["podcasts"],
    )
    async def delete_podcast_route(request: Request, podcast_id: UUID):
        request_context.require_query(request, set())
        await request_context.require_empty_body(request)
        # 驗完請求內容後，將會讀寫儲存層的身分查詢及刪除移交工作執行緒。
        owner = (
            await run_in_threadpool(request_context.trusted_learner, request, settings)
        ).learner_id
        return await run_in_threadpool(
            podcasts.delete_podcast, owner, podcast_id, dsn=settings.dsn
        )

    @app.get(
        "/v1/podcasts/{podcast_id}/episodes/{episode_index}/audio", tags=["podcasts"]
    )
    def podcast_audio_route(request: Request, podcast_id: UUID, episode_index: int):
        owner = request_context.owner_id(request, settings)
        view = podcasts.read_podcast(owner, podcast_id, dsn=settings.dsn)
        if view["status"] != "ready" or not 0 <= episode_index < len(view["episodes"]):
            raise request_context.ApiFailure("RESOURCE_NOT_FOUND")
        # 以已就緒分集的資料取出音訊 ID，開檔時再核對擁有者和儲存類型。
        artifact_id = UUID(view["episodes"][episode_index]["audio"]["artifact_id"])
        return artifact_response(
            request,
            open_verified_artifact(
                owner, artifact_id, dsn=settings.dsn, kind="podcast_audio", stream=True
            ),
            "audio/flac",
        )
