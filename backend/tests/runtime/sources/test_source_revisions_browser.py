"""以真 API、DB、轉檔及 worker 驗證來源流程，語意回應使用受控 fixture。"""

import httpx
import psycopg
from uuid import uuid4

import runtime.api.app as api
from browser_e2e_runner import PORT, local_api, main as run_browser
from runtime.workers import RuntimeWorkers
from product_fixtures import closed_loop
from test_source_revisions import pdf, revisions
from runtime.materials import material_processing as processing
from runtime.sources.source_normalization import create_draft, upload_source, normalize_next, read_sources
from runtime.sources.source_revisions import create_revision
from runtime.infra.material_runtime import MaterialAnalysisError


def test_failed_initial_source_can_be_replaced_in_browser(revisions, monkeypatch, tmp_path):
    learner, _, settings, dsn, _, _, execute, _, _, _ = revisions
    material = create_draft(learner.learner_id, 'Failed draft', str(uuid4()), dsn=dsn)
    upload_source(learner.learner_id, material, pdf('Initial readable source.'), 'Initial.pdf',
                  'application/pdf', str(uuid4()), dsn=dsn)
    assert normalize_next(dsn=dsn)
    source, = read_sources(learner.learner_id, material, dsn=dsn)["sources"]
    create_revision(learner.learner_id, material, [source['normalization_id']], str(uuid4()), settings, dsn=dsn)
    with monkeypatch.context() as patch:
        def fail(*args, **kwargs):
            raise MaterialAnalysisError('SEMANTIC_OUTPUT_INVALID')  # 截斷已改為可自動重試
        patch.setattr(processing, 'analyze_material', fail)
        assert execute().status == 'failed'
    recovery = tmp_path / 'Recovery.pdf'
    recovery.write_bytes(pdf('A stack removes the last inserted element first.'))
    monkeypatch.setenv('STUDYDY_E2E_REMOVAL_MATERIAL', str(material))
    monkeypatch.setenv('STUDYDY_E2E_REMOVAL_PDF', str(recovery))

    def reject(*args, **kwargs):
        raise AssertionError('MODEL_NOT_ALLOWED')

    monkeypatch.setattr(httpx.HTTPTransport, 'handle_request', reject)
    app = api.create_app(api.ApiSettings(profile='local', public_origin=f'http://127.0.0.1:{PORT}',
                                        secure_cookie=False, local_config=settings, dsn=dsn))
    worker = RuntimeWorkers(dsn, settings)
    worker.start()
    try:
        with local_api(app):
            assert run_browser('e2e/api/material-flow/failed-source-removal.spec.ts') == 0
    finally:
        worker.stop()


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
        connection.execute("DELETE FROM material_notes")
    monkeypatch.setenv("STUDYDY_E2E_INITIAL_REAL", "true")
    monkeypatch.setenv("STUDYDY_E2E_INITIAL_PDF", str(source))
    before = len(requests)
    app = api.create_app(api.ApiSettings(
        profile="local",
        public_origin=f"http://127.0.0.1:{PORT}",
        secure_cookie=False,
        local_config=settings,
        dsn=dsn,
    ))
    worker = RuntimeWorkers(dsn, settings)
    worker.start()
    try:
        with local_api(app):
            assert run_browser("e2e/api/material-flow/initial-sources.spec.ts") == 0
    finally:
        worker.stop()
    assert attempts == []
    evidence_pages = {
        row[1]
        for request in requests[before:]
        for section in request["sections"]
        for row in section["evidence"]
    }
    assert evidence_pages == {1, 2, 3}
