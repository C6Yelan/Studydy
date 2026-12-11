"""使用隔離 DB、合成來源與受控模型。

對象：runtime.sources.source_normalization。涵蓋草稿新增、上傳與重播、格式轉換、失敗重試和原始來源回查。持久案例需隔離 PostgreSQL，兩項轉檔沙箱檢查獨立執行。
"""

from copy import deepcopy
import io
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select
from document_normalization.converter import convert, conversion_policy, MIME
from runtime.sources.source_normalization import (
    create_draft,
    upload_source,
    read_sources,
    normalize_next,
)
from runtime.errors import SourceError
from runtime.sources.source_revisions import create_revision
from runtime.sources.source_resolver import bind_structure_input
from runtime.storage.knowledge_reads import resolve_evidence_source
from runtime.storage.knowledge_structures import read_knowledge_structure
from runtime.storage.artifacts import open_verified_artifact
from runtime.storage.tables import MaterialSourceSet, SourceNormalization, Artifact
from runtime.storage.database import database_session
from runtime.materials.material_processing import (
    claim_next_material_processing_run,
    _record_progress,
)
from runtime.materials.material_discard import request_material_discard
from backend.tests.product_fixtures import publish_fixture_structure, closed_loop


pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[4]
TEXT = b"Stacks\nA stack follows LIFO order.\nPush adds an item to the top of the stack.\nPop removes the most recently added item.\n"


def test_source_round_trip_freeze_resume_and_owned_delete(
    closed_loop, tmp_path, monkeypatch
):
    learner, old_source, settings, old_structure, dsn, _ = closed_loop
    owner = learner.learner_id
    material = create_draft(owner, "notes.txt", "draft", dsn=dsn)
    assert create_draft(owner, "notes.txt", "draft", dsn=dsn) == material
    upload_source(
        owner, material, TEXT, "notes.txt", "text/plain", "upload-source", dsn=dsn
    )
    with pytest.raises(SourceError, match="IDEMPOTENCY_CONFLICT"):
        upload_source(
            owner,
            material,
            TEXT + b"changed",
            "notes.txt",
            "text/plain",
            "upload-source",
            dsn=dsn,
        )
    assert normalize_next(dsn=dsn)
    ready = read_sources(owner, material, dsn=dsn)["sources"][0]
    assert ready["status"] == "ready" and ready["page_count"] == 1
    assert not normalize_next(dsn=dsn)
    run = create_revision(
        owner, material, [ready["normalization_id"]], "run", settings, dsn=dsn
    )
    assert run.input_source_set_id
    with database_session(dsn) as session:
        frozen = deepcopy(
            session.get(MaterialSourceSet, run.input_source_set_id).manifest
        )
        artifact_ids = session.scalars(
            select(Artifact.artifact_id).where(Artifact.material_id == material)
        ).all()
    claim = claim_next_material_processing_run(dsn=dsn)
    assert claim.run.run_id == run.run_id
    for stage in ("evidence", "semantics", "publishing"):
        _record_progress(run.run_id, stage, 1, 1, dsn=dsn)
    from pdf_evidence import material_pipeline

    monkeypatch.setattr(
        material_pipeline, "material_request_fits", lambda *_, **kwargs: True
    )
    with open_verified_artifact(owner, run.source_artifact_id, dsn=dsn) as pdf:
        source_path = tmp_path / "normalized-fixture.pdf"
        source_path.write_bytes(pdf.file.read())
        source_sha = pdf.sha256

    def semantics(_client, **request):
        handle = request["request"]["sections"][0]["evidence"][0][0]
        return {
            "concepts": [
                {"l": "堆疊", "a": ["Stack"], "c": [{"m": "堆疊", "s": [handle]}]}
            ],
            "relations": [],
        }

    from runtime.sources.source_resolver import _input

    source_request = {
        "media_type": "application/pdf",
        "source_path": str(source_path),
        "expected_source_sha256": source_sha,
    }
    document = material_pipeline.analyze_material(
        [source_request],
        _input(owner, run.run_id, dsn=dsn),
        settings,
        run_id=str(run.run_id),
        semantic_call=semantics,
    )
    document = bind_structure_input(owner, run.run_id, document, dsn=dsn)
    published = publish_fixture_structure(
        owner, material, run.run_id, document, dsn=dsn
    )
    assert published.document["schema"] == "knowledge-structure/v1"
    assert published.view["schema"] == "knowledge-structure-view/v1"
    evidence = document["evidence"][0]["evidence_id"]
    source = resolve_evidence_source(
        owner, material, published.revision, evidence, dsn=dsn
    )
    assert (
        source["format"] == "txt"
        and source["normalized_page"] == 1
        and "原文第" in source["label"]
    )
    assert source["original_url"].startswith("/v1/artifacts/")
    with pytest.raises(Exception):
        resolve_evidence_source(
            uuid4(), material, published.revision, evidence, dsn=dsn
        )
    assert (
        read_knowledge_structure(
            owner, material, revision=published.revision, dsn=dsn
        ).document
        == document
    )
    with database_session(dsn) as session:
        assert (
            session.get(MaterialSourceSet, run.input_source_set_id).manifest == frozen
        )
    assert request_material_discard(owner, material, dsn=dsn) == "removed"
    with database_session(dsn) as session:
        assert all(session.get(Artifact, a) is None for a in artifact_ids)
    assert (
        read_knowledge_structure(
            owner, old_source.material_id, revision=old_structure["revision"], dsn=dsn
        ).document
        == old_structure
    )


@pytest.fixture
def upload_text_source(closed_loop):
    owner, dsn = closed_loop[0].learner_id, closed_loop[4]

    def upload(name, draft_key, upload_key, content=TEXT):
        material = create_draft(owner, name, draft_key, dsn=dsn)
        source = upload_source(
            owner, material, content, name, "text/plain", upload_key, dsn=dsn
        )
        return material, source

    return upload


def test_invalid_source_failure_is_durable_and_get_is_read_only(
    closed_loop, upload_text_source
):
    owner = closed_loop[0].learner_id
    dsn = closed_loop[4]
    material, _ = upload_text_source("bad.txt", "draft-invalid", "bad", b"\xff")
    assert normalize_next(dsn=dsn)
    before = read_sources(owner, material, dsn=dsn)["sources"]
    assert (
        before[0]["status"] == "failed" and before[0]["error_code"] == "UTF8_REQUIRED"
    )
    assert read_sources(owner, material, dsn=dsn)["sources"] == before
    assert not normalize_next(dsn=dsn)
    assert request_material_discard(owner, material, dsn=dsn) == "removed"


@pytest.mark.parametrize("extension", [".docx", ".pptx", ".txt", ".md"])
def test_real_converter_inside_sandbox(extension):
    import pymupdf

    if extension in (".docx", ".pptx"):
        data = (ROOT / "backend/tests/fixtures" / ("sample" + extension)).read_bytes()
    else:
        data = (
            ("# Text\n" if extension == ".md" else "")
            + "中文字與 code\n"
            + "long_line_" * 40
            + "\n<script>never_execute</script>\n![remote](https://example.invalid/asset)\n"
        ).encode()
    pdf, mapping = convert(data, extension, MIME[extension], conversion_policy())
    with pymupdf.open(stream=pdf, filetype="pdf") as document:
        text = "".join(p.get_text() for p in document)
        assert mapping["page_count"] == len(document) > 0
        if extension == ".pptx":
            assert [
                r["origin_locator"]["original_slide_number"] for r in mapping["records"]
            ] == [1, 3]
            assert (
                "HIDDEN_SLIDE_MARKER" not in text and "PRIVATE_NOTES_MARKER" not in text
            )
        if extension == ".txt":
            assert text.replace("\n", "").count("long_line_") == 40
        if extension == ".md":
            assert "[圖片未載入]" in text and "<script>never_execute</script>" in text


def test_source_api_owner_download_and_no_model(closed_loop, monkeypatch):
    from fastapi.testclient import TestClient
    import runtime.api.app as api
    import httpx

    learner, _, settings, _, dsn, token = closed_loop
    attempts = []

    def reject(*args, **kwargs):
        attempts.append("HTTP")
        raise AssertionError("MODEL_NOT_ALLOWED")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reject)
    app = api.create_app(
        api.ApiSettings(
            profile="local",
            public_origin="http://127.0.0.1:4173",
            secure_cookie=False,
            local_config=settings,
            dsn=dsn,
        )
    )
    client = TestClient(app)
    client.cookies.set("studydy_session", token)
    capabilities = client.get("/v1/source-capabilities")
    assert capabilities.status_code == 200
    formats = capabilities.json()["formats"]
    assert {item["extension"] for item in formats if item["kind"] == "document"} == set(
        MIME
    )
    assert {item["extension"] for item in formats if item["kind"] != "document"} == {
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".mp3",
        ".m4a",
        ".wav",
        ".mp4",
    }
    assert (
        capabilities.json()["youtube"] is True
        and capabilities.json()["max_images"] == 50
    )
    with monkeypatch.context() as missing_tools:
        missing_tools.setattr(
            "document_normalization.converter.shutil.which", lambda _: None
        )
        unavailable = client.get("/v1/source-capabilities")
        assert [item["extension"] for item in unavailable.json()["formats"]] == [".pdf"]
        from document_normalization.converter import NormalizationError

        with pytest.raises(NormalizationError, match="NORMALIZER_UNAVAILABLE"):
            conversion_policy()

    headers = {"Origin": "http://127.0.0.1:4173", "Idempotency-Key": "api-draft"}
    response = client.post(
        "/v1/materials",
        json={"schema": "material-draft-create/v1", "display_name": "source.md"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    material = response.json()["material_id"]
    path = f"/v1/materials/{material}/sources"
    upload = {
        **headers,
        "Idempotency-Key": "api-upload",
        "Content-Type": "text/markdown",
        "X-Material-Name": "source.md",
    }
    received = client.post(
        path, content=b"# Stacks\n\nA stack follows LIFO order.\n", headers=upload
    )
    assert received.status_code == 202, received.text
    original = received.json()["sources"][0]["original_artifact_id"]
    own = client.get(f"/v1/artifacts/{original}/download")
    assert own.status_code == 200 and own.headers["content-disposition"].startswith(
        "attachment;"
    )
    assert (
        own.headers["x-content-type-options"] == "nosniff"
        and own.headers["cache-control"] == "private, no-store"
    )
    assert client.get(f"/v1/artifacts/{original}").status_code == 404
    foreign = TestClient(app)
    account = foreign.post(
        "/v1/accounts",
        json={
            "email": "source_b@example.com",
            "password": "Synthetic test password 42",
        },
        headers=headers,
    )
    assert account.status_code == 201
    assert foreign.get(path).status_code == 404
    assert foreign.get(f"/v1/artifacts/{original}/download").status_code == 404
    assert normalize_next(dsn=dsn)
    ready = client.get(path).json()["sources"][0]
    preview = client.get(f"/v1/artifacts/{ready['normalized_artifact_id']}")
    assert (
        preview.status_code == 200
        and preview.headers["content-type"] == "application/pdf"
    )
    assert "content-disposition" not in preview.headers and preview.headers[
        "etag"
    ].startswith('"sha256:')
    assert (
        client.get(
            f"/v1/artifacts/{ready['normalized_artifact_id']}/download"
        ).status_code
        == 404
    )
    assert (
        foreign.get(f"/v1/artifacts/{ready['normalized_artifact_id']}").status_code
        == 404
    )
    assert client.get(f"/v2/artifacts/{original}").status_code == 404
    route_keys = [
        (method, route.path)
        for route in app.routes
        for method in getattr(route, "methods", ())
    ]
    assert len(route_keys) == len(set(route_keys))
    contract = app.openapi()["paths"]
    assert all(route.startswith("/v1/") for route in contract)
    assert set(contract["/v1/materials"]["post"]["requestBody"]["content"]) == {
        "application/json"
    }
    assert (
        "text/markdown"
        in contract["/v1/materials/{material_id}/sources"]["post"]["requestBody"][
            "content"
        ]
    )
    assert (
        "application/pdf"
        in contract["/v1/artifacts/{artifact_id}"]["get"]["responses"]["200"]["content"]
    )
    assert (
        "text/markdown"
        in contract["/v1/artifacts/{artifact_id}/download"]["get"]["responses"]["200"][
            "content"
        ]
    )
    run = client.post(
        f"/v1/materials/{material}/revisions",
        json={
            "schema": "material-revision-create/v1",
            "base_revision": None,
            "normalization_ids": [ready["normalization_id"]],
        },
        headers={**headers, "Idempotency-Key": "revision"},
    )
    assert run.status_code == 202, run.text
    assert (
        run.json()["schema"] == "material-processing-run/v1"
        and run.json()["input_source_set_id"]
    )
    before = client.get(path).json()
    assert client.get(path).json() == before
    assert attempts == []


def test_expired_normalization_lease_recovers_and_ready_is_immutable(
    closed_loop, upload_text_source
):
    from datetime import UTC, datetime, timedelta
    from sqlalchemy.exc import DBAPIError

    owner = closed_loop[0].learner_id
    dsn = closed_loop[4]
    material, _ = upload_text_source("recover.txt", "recover-draft", "recover-upload")
    identity = read_sources(owner, material, dsn=dsn)["sources"][0]["normalization_id"]
    with database_session(dsn) as session:
        job = session.get(SourceNormalization, identity)
        job.status = "running"
        job.lease_token = uuid4()
        job.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    assert normalize_next(dsn=dsn)
    ready = read_sources(owner, material, dsn=dsn)["sources"][0]
    assert ready["status"] == "ready"
    with pytest.raises(DBAPIError, match="IMMUTABLE_SOURCE_BINDING"):
        with database_session(dsn) as session:
            session.get(SourceNormalization, identity).page_count = 99
    assert read_sources(owner, material, dsn=dsn)["sources"][0] == ready
    assert request_material_discard(owner, material, dsn=dsn) == "removed"
    empty = create_draft(owner, "empty.txt", "empty-draft", dsn=dsn)
    assert request_material_discard(owner, empty, dsn=dsn) == "removed"


def test_replay_does_not_require_converter_or_current_model_config(
    closed_loop, monkeypatch, upload_text_source
):
    owner = closed_loop[0].learner_id
    settings = closed_loop[2]
    dsn = closed_loop[4]
    material, source = upload_text_source("replay.txt", "replay-draft", "replay-upload")
    normalize_next(dsn=dsn)
    job = read_sources(owner, material, dsn=dsn)["sources"][0]
    run = create_revision(
        owner, material, [job["normalization_id"]], "replay-run", settings, dsn=dsn
    )

    def unavailable():
        raise AssertionError("replay must not invoke conversion policy")

    monkeypatch.setattr(
        "runtime.sources.source_normalization.conversion_policy", unavailable
    )
    assert (
        upload_source(
            owner, material, TEXT, "replay.txt", "text/plain", "replay-upload", dsn=dsn
        )
        == source
    )
    assert (
        create_revision(
            owner, material, [job["normalization_id"]], "replay-run", {}, dsn=dsn
        ).run_id
        == run.run_id
    )


def test_failed_conversion_retry_reuses_one_job_with_current_policy(
    closed_loop, upload_text_source
):
    from runtime.sources.source_normalization import retry_normalization

    owner = closed_loop[0].learner_id
    dsn = closed_loop[4]
    material, _ = upload_text_source("policy.txt", "policy-draft", "policy-upload")
    old = read_sources(owner, material, dsn=dsn)["sources"][0]["normalization_id"]
    with database_session(dsn) as session:
        job = session.get(SourceNormalization, old)
        job.status = "failed"
        job.error_code = "NORMALIZATION_FAILED"
        original_policy = deepcopy(job.policy)
        job.policy = {**original_policy, "version": 0, "remote_resources": False}
    retry_normalization(owner, material, old, dsn=dsn)
    latest = read_sources(owner, material, dsn=dsn)["sources"][0]
    assert latest["normalization_id"] == old and latest["status"] == "pending"
    with database_session(dsn) as session:
        assert session.get(SourceNormalization, old).policy == original_policy
        assert (
            len(
                session.scalars(
                    select(SourceNormalization.normalization_id).where(
                        SourceNormalization.source_id == latest["source_id"]
                    )
                ).all()
            )
            == 1
        )
    assert normalize_next(dsn=dsn)
    assert read_sources(owner, material, dsn=dsn)["sources"][0]["status"] == "ready"


@pytest.mark.parametrize(
    "part",
    [
        "word/embeddings/oleObject1.bin",
        "word/activeX/activeX1.bin",
        "word/vbaProject.bin",
    ],
)
def test_embedded_active_office_parts_are_rejected_in_sandbox(part):
    import zipfile
    from document_normalization.converter import NormalizationError

    original = ROOT / "backend/tests/fixtures/sample.docx"
    buffer = io.BytesIO()
    with (
        zipfile.ZipFile(original) as old,
        zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as modified,
    ):
        for name in old.namelist():
            modified.writestr(name, old.read(name))
        modified.writestr(part, b"Synthetic active-object marker")
    with pytest.raises(NormalizationError, match="OFFICE_ACTIVE_OR_ENCRYPTED"):
        convert(buffer.getvalue(), ".docx", MIME[".docx"], conversion_policy())


def test_discard_waits_for_source_lease_then_cleans_all_artifacts(
    closed_loop, upload_text_source
):
    from datetime import UTC, datetime, timedelta
    from runtime.materials.material_discard import purge_discarded_material

    owner = closed_loop[0].learner_id
    dsn = closed_loop[4]
    material, _ = upload_text_source(
        "discard.txt", "discard-source-draft", "discard-source-upload"
    )
    job_id = read_sources(owner, material, dsn=dsn)["sources"][0]["normalization_id"]
    with database_session(dsn) as session:
        job = session.get(SourceNormalization, job_id)
        job.status = "running"
        job.lease_token = uuid4()
        job.lease_expires_at = datetime.now(UTC) + timedelta(seconds=120)
    assert request_material_discard(owner, material, dsn=dsn) == "removing"
    assert not normalize_next(dsn=dsn)
    with database_session(dsn) as session:
        session.get(SourceNormalization, job_id).lease_expires_at = datetime.now(
            UTC
        ) - timedelta(seconds=1)
    assert purge_discarded_material(owner, material, dsn=dsn)
    with database_session(dsn) as session:
        assert (
            session.scalar(select(Artifact).where(Artifact.material_id == material))
            is None
        )


@pytest.mark.parametrize("extension,expected_pages", [(".doc", 3), (".ppt", 2)])
def test_legacy_office_source_is_saved_and_converted(
    closed_loop, extension, expected_pages
):
    owner = closed_loop[0].learner_id
    dsn = closed_loop[4]
    material = create_draft(
        owner, "sample" + extension, "legacy-draft" + extension, dsn=dsn
    )
    data = (ROOT / "backend/tests/fixtures" / ("sample" + extension)).read_bytes()
    upload_source(
        owner,
        material,
        data,
        "sample" + extension,
        MIME[extension],
        "legacy-upload" + extension,
        dsn=dsn,
    )
    assert normalize_next(dsn=dsn)
    source = read_sources(owner, material, dsn=dsn)["sources"][0]
    assert source["status"] == "ready" and source["page_count"] == expected_pages
    with open_verified_artifact(
        owner, source["original_artifact_id"], dsn=dsn
    ) as original:
        assert original.file.read() == data
    assert request_material_discard(owner, material, dsn=dsn) == "removed"
