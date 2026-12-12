"""提供教材研究的查閱、來源選擇及提交入口。

- 讀取研究狀態和候選來源，處理選取、取消、重試與刪除。
- 在使用者確認後提交選定的來源。
關係：由 app.py 註冊，研究工作與來源處理由 research.py 負責。
流程位置：研究頁 → 身分與操作確認 → 研究工作或來源提交。
"""

from . import request_context
from copy import deepcopy
from datetime import datetime
from typing import Annotated, Literal
from typing_extensions import NotRequired, TypedDict
from uuid import UUID
from fastapi import Request
from pydantic import BaseModel, ConfigDict, PlainSerializer
from ..research import research


# 保留原回應的 UTC 偏移量 +00:00，避免預設序列化改成 Z。
ResearchDateTime = Annotated[datetime, PlainSerializer(lambda value: value.isoformat(), when_used="json")]


class ResearchTopicProgress(TypedDict):
    topic_index: int
    topic: str
    status: Literal["waiting", "searching", "reading", "completed"]
    available_source_count: int


class ResearchCoverage(TypedDict):
    topic: str
    status: str


class ResearchSearchFailure(TypedDict):
    stage: str
    error_code: str


class ResearchProgress(TypedDict):
    stage: str
    completed: int | None
    total: int | None
    unit: Literal["queries", "sources"]
    topic_progress: list[ResearchTopicProgress]
    completed_topics: int
    total_topics: int
    started_at: ResearchDateTime
    topics: list[ResearchCoverage]
    summary: str
    finish_reason: str | None
    search_failure: NotRequired[ResearchSearchFailure]
    waiting_until: float | None


class ResearchCandidate(TypedDict, total=False):
    id: str
    kind: str
    title: str
    authors: str | None
    year: int | None
    url: str
    license: str | None
    license_url: str | None
    state: str
    error_code: str | None
    acquisition: dict[str, str | None]
    review: dict[str, str | None]
    eligible: bool


class ResearchRun(TypedDict):
    status: str
    output_binding: dict[str, str | None] | None


class ResearchDetail(TypedDict):
    research_id: UUID
    material_id: UUID | None
    query: str
    status: str
    selection: list[str]
    error_code: str | None
    run_id: UUID | None
    created_at: ResearchDateTime
    candidates: list[ResearchCandidate]
    progress: ResearchProgress | None
    is_current_revision: NotRequired[bool | None]
    approved_scope: NotRequired[dict | None]
    deleted: NotRequired[bool]
    run: NotRequired[ResearchRun | None]


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["acquire", "cancel", "retry"]
    selected: list[str] | None = None


class Confirm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: Literal[True]


def install(app, settings):
    @app.get("/v1/materials/{material_id}/research")
    def listing(request: Request, material_id: UUID):
        return research.listing(request_context.owner_id(request, settings), material_id, dsn=settings.dsn)

    @app.get("/v1/research/{identity}")
    def read(request: Request, identity: UUID) -> ResearchDetail:
        return research.read(request_context.owner_id(request, settings), identity, dsn=settings.dsn)

    @app.delete("/v1/research/{identity}")
    def delete(request: Request, identity: UUID):
        return research.delete(request_context.owner_id(request, settings), identity, dsn=settings.dsn)

    @app.post("/v1/research/{identity}/actions")
    def action(request: Request, identity: UUID, body: Action) -> ResearchDetail:
        return research.action(
            request_context.owner_id(request, settings),
            identity,
            body.action,
            body.selected,
            dsn=settings.dsn,
        )

    @app.post("/v1/research/{identity}/submit", status_code=202)
    def submit(request: Request, identity: UUID, body: Confirm) -> ResearchDetail:
        # 請求模型要求 confirmed 為 true，讓提交來源必須由使用者明確確認。
        return research.submit(
            request_context.owner_id(request, settings), identity, deepcopy(settings.local_config), dsn=settings.dsn
        )
