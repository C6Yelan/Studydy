"""以真 API、DB、轉檔及 worker 驗證來源流程，語意回應使用受控 fixture。

對象：來源新增與版本更新介面，透過 API 執行 runtime.sources.source_revisions 和教材 worker。
"""

from contextlib import contextmanager
import httpx
import psycopg
from uuid import uuid4

from backend.tests.browser_e2e_runner import browser_app, local_api, main as run_browser
from runtime.workers import RuntimeWorkers
from backend.tests.product_fixtures import closed_loop
from backend.tests.source_revision_test_support import pdf, revisions
from runtime.materials import material_processing as processing
from runtime.sources.source_normalization import (
    create_draft,
    upload_source,
    normalize_next,
    read_sources,
)
from runtime.sources.source_revisions import create_revision
from runtime.infra.material_runtime import MaterialAnalysisError

import pytest


pytestmark = pytest.mark.integration


@contextmanager
def source_browser_api(settings, dsn):
    app = browser_app(settings, dsn)
    worker = RuntimeWorkers(dsn, settings)
    worker.start()
    try:
        with local_api(app):
            yield
    finally:
        worker.stop()


def test_failed_initial_source_can_be_replaced_in_browser(
    revisions, monkeypatch, tmp_path
):
    learner, _, settings, dsn, _, _, execute, _, _, _ = revisions
    material = create_draft(learner.learner_id, "Failed draft", str(uuid4()), dsn=dsn)
    upload_source(
        learner.learner_id,
        material,
        pdf("Initial readable source."),
        "Initial.pdf",
        "application/pdf",
        str(uuid4()),
        dsn=dsn,
    )
    assert normalize_next(dsn=dsn)
    (source,) = read_sources(learner.learner_id, material, dsn=dsn)["sources"]
    create_revision(
        learner.learner_id,
        material,
        [source["normalization_id"]],
        str(uuid4()),
        settings,
        dsn=dsn,
    )
    with monkeypatch.context() as patch:

        def fail(*args, **kwargs):
            raise MaterialAnalysisError(
                "SEMANTIC_OUTPUT_INVALID"
            )  # 截斷已改為可自動重試

        patch.setattr(processing, "analyze_material", fail)
        assert execute().status == "failed"
    recovery = tmp_path / "Recovery.pdf"
    recovery.write_bytes(pdf("A stack removes the last inserted element first."))
    monkeypatch.setenv("STUDYDY_E2E_REMOVAL_MATERIAL", str(material))
    monkeypatch.setenv("STUDYDY_E2E_REMOVAL_PDF", str(recovery))

    def reject(*args, **kwargs):
        raise AssertionError("MODEL_NOT_ALLOWED")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reject)
    with source_browser_api(settings, dsn):
        assert run_browser("e2e/api/material-flow/failed-source-removal.spec.ts") == 0


def test_real_initial_multiple_sources_browser(revisions, monkeypatch, tmp_path):
    _, _, settings, dsn, _, _, _, _, _, requests = revisions
    source = tmp_path / "Initial.pdf"
    source.write_bytes(pdf("A stack removes the last inserted element first."))
    attempts = []

    def reject(*args, **kwargs):
        attempts.append("unexpected-model-http")
        raise AssertionError("MODEL_NOT_ALLOWED")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reject)
    # 發布後自動排入的複習速覽另由筆記測試驗證；這裡只驗教材分析不外呼模型。
    from runtime.materials import knowledge_publication

    monkeypatch.setattr(knowledge_publication, "enqueue_notes", lambda *args: None)
    with psycopg.connect(dsn) as connection:
        # 同時清掉 fixture 已排入的速覽，避免筆記 worker 在瀏覽器測試期間先呼叫模型。
        connection.execute("DELETE FROM material_notes")
    monkeypatch.setenv("STUDYDY_E2E_INITIAL_REAL", "true")
    monkeypatch.setenv("STUDYDY_E2E_INITIAL_PDF", str(source))
    before = len(requests)
    with source_browser_api(settings, dsn):
        assert run_browser("e2e/api/material-flow/initial-sources.spec.ts") == 0
    assert attempts == []
    evidence_pages = {
        row[1]
        for request in requests[before:]
        for section in request["sections"]
        for row in section["evidence"]
    }
    assert evidence_pages == {1, 2, 3}
