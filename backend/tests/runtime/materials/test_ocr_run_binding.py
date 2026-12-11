"""OCR 執行次數包含局部重辨識，發布後仍須原值讀回。

對象：pdf_evidence 的 OCR 處理統計如何經 runtime.materials 發布和讀回。
環境：需隔離 PostgreSQL，OCR 與語意回應使用替身。
"""

from io import BytesIO
from uuid import UUID

from fastapi.testclient import TestClient

from backend.tests.product_fixtures import (
    ORIGIN,
    _app,
    closed_loop,
    publish_fixture_structure,
    seed_pdf,
    seed_run,
)
from runtime.materials import material_processing as processing
from backend.tests.pdf_evidence_test_support import (
    Client,
    RecoveryArchive,
    _request,
    _settings,
    recovery_fixture_data,
)
from pdf_evidence import material_pipeline as pipeline, ocr_recovery

import pytest


pytestmark = pytest.mark.integration


def test_single_page_recovery_survives_publication_and_run_api(
    closed_loop, tmp_path, monkeypatch
):
    learner, _, _, native_document, dsn, token = closed_loop
    native_run = processing.read_material_processing_run(
        learner.learner_id, UUID(native_document["run_id"]), dsn=dsn
    )
    assert native_run.output_binding["ocr_calls"] == 0
    source, saved, binding = recovery_fixture_data(tmp_path)
    settings = _settings(tmp_path)
    original = seed_pdf(
        learner.learner_id, BytesIO(source.read_bytes()), "ocr-recovery", dsn=dsn
    )
    run = seed_run(
        learner.learner_id, original.material_id, "ocr-run", settings, dsn=dsn
    )
    claim = processing.claim_next_material_processing_run(dsn=dsn)
    assert claim.run.run_id == run.run_id
    requests = []

    class OCR:
        def request(self, request, **kwargs):
            requests.append(request)
            return {
                "schema": "local-ocr-response/v1",
                "request_id": request["request_id"],
                "blocks": [
                    {
                        "type": "table",
                        "bbox": [0, 0, 1000, 1000],
                        "text": "復原的表格資料。",
                    }
                ],
            }

        def close(self):
            pass

        def abort(self):
            pass

    monkeypatch.setattr(ocr_recovery, "start_ocr_process", lambda _: OCR())
    monkeypatch.setattr(
        pipeline,
        "material_request_fits",
        lambda client, lock, request, **kwargs: all(
            len(row[3]) < 100
            for section in request["sections"]
            for row in section["evidence"]
        ),
    )
    result = pipeline.analyze_material(
        [_request(source)],
        binding,
        settings,
        run_id=str(run.run_id),
        client=Client(),
        analysis_archive=RecoveryArchive(saved),
        semantic_call=lambda *args, **kwargs: {
            "concepts": [{"l": "表格", "a": [], "c": [{"m": None, "s": [1]}]}],
            "relations": [],
        },
    )
    assert len(requests) == 1 and result["metrics"]["ocr_calls"] == 2
    for stage in ("evidence", "semantics", "publishing"):
        processing._record_progress(run.run_id, stage, 1, 1, dsn=dsn)
    published = publish_fixture_structure(
        learner.learner_id, original.material_id, run.run_id, result, dsn=dsn
    )
    assert published.document["metrics"]["ocr_calls"] == 2
    stored = processing.read_material_processing_run(
        learner.learner_id, run.run_id, dsn=dsn
    )
    assert stored.output_binding["ocr_calls"] == 2
    client = TestClient(_app(dsn, tmp_path, monkeypatch), base_url=ORIGIN)
    client.cookies.set("studydy_session", token)
    response = client.get(f"/v1/material-processing-runs/{run.run_id}")
    assert response.status_code == 200, response.json()
    assert response.json()["output_binding"]["page_count"] == 1
    assert response.json()["status"] == published.document["status"]["processing"]
