from . import request_context
from typing import Literal
from uuid import UUID
from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field
from .. import podcast_videos
from ..errors import SourceError
from ..storage.artifacts import open_verified_artifact
from .media import artifact_response


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["retry", "cancel"]
    expected_version: int = Field(ge=1)


def install(app, settings):
    @app.get("/v1/podcasts/{identity}/episodes/{index}/video")
    def read(request: Request, identity: UUID, index: int):
        return podcast_videos.read(request_context.owner_id(request, settings), identity, index, dsn=settings.dsn)

    @app.post("/v1/podcasts/{identity}/episodes/{index}/video", status_code=202)
    def prepare(request: Request, identity: UUID, index: int):
        return podcast_videos.prepare(request_context.owner_id(request, settings), identity, index, dsn=settings.dsn)

    @app.delete("/v1/podcasts/{identity}/episodes/{index}/video")
    def remove(request: Request, identity: UUID, index: int):
        return podcast_videos.remove(request_context.owner_id(request, settings), identity, index, dsn=settings.dsn)

    @app.post("/v1/podcasts/{identity}/episodes/{index}/video/actions")
    def action(request: Request, identity: UUID, index: int, body: Action):
        return podcast_videos.action(
            request_context.owner_id(request, settings),
            identity,
            index,
            body.action,
            body.expected_version,
            dsn=settings.dsn,
        )

    @app.get("/v1/podcasts/{identity}/episodes/{index}/video/media")
    def media(request: Request, identity: UUID, index: int):
        learner = request_context.owner_id(request, settings)
        manifest = podcast_videos.ready_manifest(
            learner, identity, index, dsn=settings.dsn
        )
        if manifest is None:
            raise SourceError("RESOURCE_NOT_FOUND")
        return artifact_response(
            request,
            open_verified_artifact(
                learner, manifest["artifact_id"], dsn=settings.dsn, stream=True
            ),
            "video/mp4",
        )
