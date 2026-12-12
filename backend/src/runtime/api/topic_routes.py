"""提供主題規劃、批准及依選定來源建立教材的入口。

- 建立及查閱主題規劃，管理規劃的重試與取消。
- 提交批准內容、學習目標與後續要使用的來源。
關係：由 app.py 註冊，規劃狀態、研究與新教材交給 topics.py。
流程位置：主題規劃畫面 → 批准規劃 → 研究來源與建立教材。
"""

from . import request_context
from typing import Literal
from datetime import date
from typing_extensions import NotRequired, TypedDict
from uuid import UUID
from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field
from ..research import topics
from .research_routes import ResearchDateTime, ResearchDetail


class PendingGoal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_date: date
    target_percent: Literal[60, 80, 100]


class TopicDetail(TypedDict):
    topic_id: UUID
    learning_goal: dict | None
    material_id: UUID | None
    base_revision: str | None
    request: str
    proposal: dict | None
    version: int
    status: str
    research_id: UUID | None
    error_code: str | None
    created_at: ResearchDateTime
    generation_provider: str | None
    approved_at: ResearchDateTime | None
    research: NotRequired[ResearchDetail]


class Create(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request: str = Field(min_length=1, max_length=1000)
    material_id: UUID | None = None
    learning_goal: PendingGoal | None = None


class Approve(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    proposal: dict
    learning_goal: PendingGoal | None = None


class Sources(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selected: list[str] = Field(min_length=1)


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["retry", "cancel"]
    expected_version: int = Field(ge=1)


def install(app, settings):
    def owner(request, allowed=None):
        request_context.require_query(request, allowed or set())
        return request_context.trusted_learner(request, settings).learner_id

    @app.get("/v1/topics")
    def listing(request: Request, material_id: UUID | None = None):
        return topics.listing(
            owner(request, {"material_id"}), material_id=material_id, dsn=settings.dsn
        )

    @app.post("/v1/topics", status_code=202)
    def create(request: Request, body: Create):
        return topics.create(
            owner(request),
            body.request,
            request_context.idempotency_key(request),
            material_id=body.material_id,
            learning_goal=body.learning_goal.model_dump(mode="json") if body.learning_goal else None,
            dsn=settings.dsn,
        )

    @app.get("/v1/topics/{identity}")
    def read(request: Request, identity: UUID) -> TopicDetail:
        return topics.read(owner(request), identity, dsn=settings.dsn)

    @app.post("/v1/topics/{identity}/approve")
    def approve(request: Request, identity: UUID, body: Approve):
        # 省略目標欄位與明確傳入 null 是不同的批准意圖，服務會一併納入重送核對。
        return topics.approve(
            owner(request),
            identity,
            body.expected_version,
            body.proposal,
            request_context.idempotency_key(request),
            settings=body.model_dump(mode="json", exclude_unset=True, include={"learning_goal"}),
            dsn=settings.dsn,
        )

    @app.post("/v1/topics/{identity}/material", status_code=202)
    def material(request: Request, identity: UUID, body: Sources):
        # 由服務核對規劃已批准，再用選定的研究來源建立教材。
        return topics.create_material(
            owner(request), identity, body.selected, dsn=settings.dsn
        )

    @app.post("/v1/topics/{identity}/actions")
    def action(request: Request, identity: UUID, body: Action):
        return topics.action(
            owner(request),
            identity,
            body.action,
            body.expected_version,
            dsn=settings.dsn,
        )
