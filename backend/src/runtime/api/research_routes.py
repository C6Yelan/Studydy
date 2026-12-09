from . import request_context
from copy import deepcopy
from typing import Literal
from uuid import UUID
from fastapi import Request
from pydantic import BaseModel, ConfigDict
from .. import research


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
    def read(request: Request, identity: UUID):
        return research.read(request_context.owner_id(request, settings), identity, dsn=settings.dsn)

    @app.delete("/v1/research/{identity}")
    def delete(request: Request, identity: UUID):
        return research.delete(request_context.owner_id(request, settings), identity, dsn=settings.dsn)

    @app.post("/v1/research/{identity}/actions")
    def action(request: Request, identity: UUID, body: Action):
        return research.action(
            request_context.owner_id(request, settings),
            identity,
            body.action,
            body.selected,
            dsn=settings.dsn,
        )

    @app.post("/v1/research/{identity}/submit", status_code=202)
    def submit(request: Request, identity: UUID, body: Confirm):
        return research.submit(
            request_context.owner_id(request, settings), identity, deepcopy(settings.local_config), dsn=settings.dsn
        )
