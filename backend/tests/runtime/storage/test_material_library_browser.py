"""新瀏覽器從 server library 找回教材；所有 reopen 必須維持原資料與零模型呼叫。

對象：教材庫介面經 runtime.api.app 讀回已發布教材和保存的學習入口。
環境：需隔離 PostgreSQL 與瀏覽器。
"""

import httpx

import runtime.api.app as api_app
from backend.tests.browser_e2e_runner import browser_app, local_api, main as run_browser
from backend.tests.product_fixtures import (
    library_materials,
    product_snapshot,
    closed_loop,
)

import pytest


pytestmark = pytest.mark.integration


def test_library_browser_reads_existing_records_without_generation(
    library_materials, monkeypatch
):
    fixture = library_materials
    monkeypatch.setattr(api_app, "runtime_binding", lambda _: {})
    app = browser_app(fixture["settings"], fixture["dsn"])
    writes = []
    read_paths = []
    model_calls = []

    @app.middleware("http")
    async def observe_requests(request, call_next):
        path = request.url.path
        if request.method == "GET":
            read_paths.append(path)
        # 頁首會領取未看過的升級／徽章；沒有可領取時不改資料，由下方 DB 快照確認。
        elif not path.startswith(
            ("/v1/session", "/v1/learning-activity/celebrations/claim")
        ):
            writes.append(path)
        return await call_next(request)

    def reject_outgoing_http(*_args, **_kwargs):
        model_calls.append("unexpected-http")
        raise AssertionError("REOPEN_MUST_NOT_CALL_MODEL")

    # backend 的模型 HTTP 邊界禁止外呼；Browser→API 使用真 TCP，不經此 transport。
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reject_outgoing_http)
    monkeypatch.setenv("STUDYDY_E2E_LIBRARY", "true")
    before = product_snapshot(fixture["dsn"])
    with local_api(app):
        assert run_browser("e2e/api/material-flow/material-library.spec.ts") == 0
    assert product_snapshot(fixture["dsn"]) == before
    assert writes == [] and model_calls == []
    material_id = fixture["first"].material_id
    for structure in (fixture["structure"], fixture["second_structure"]):
        assert (
            f"/v1/materials/{material_id}/knowledge-structures/{structure['revision']}"
            in read_paths
        )
        assert f"/v1/material-processing-runs/{structure['run_id']}" in read_paths
    assert f"/v1/artifacts/{fixture['first'].artifact_id}" in read_paths
