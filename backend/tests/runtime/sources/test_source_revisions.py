"""來源版本、失敗接續、品質提示與併發的真 DB 回歸。

對象：runtime.sources.source_revisions 的新版來源集合與教材處理／發布工作。
"""

from copy import deepcopy
from uuid import uuid4

import pymupdf
import pytest
from sqlalchemy import select

from backend.tests.source_revision_test_support import pdf, revisions
from backend.tests.product_fixtures import closed_loop, seed_study_session
from runtime.materials.material_processing import (
    claim_next_material_processing_run,
    execute_claimed_material_processing_run,
    request_material_processing_cancellation,
)
from runtime.sources.source_normalization import (
    create_draft,
    normalize_next,
    read_sources,
    upload_source,
)
from runtime.errors import SourceError
from runtime.sources.source_revisions import create_revision
from runtime.storage.knowledge_structures import read_knowledge_structure
from runtime.storage.knowledge_reads import resolve_evidence_source
from runtime.storage.tables import KnowledgeStructure, Material, MaterialSourceSet
from runtime.storage.database import database_session


pytestmark = pytest.mark.integration


def test_append_uses_only_new_semantics_preserves_history_and_replays_after_promotion(
    revisions,
):
    learner, material, settings, dsn, add, start, execute, r1, old, requests = revisions
    study = seed_study_session(learner, material, old["revision"], "study", dsn=dsn)
    snapshot = deepcopy(old)
    second = add("B.pdf", "A queue removes the first inserted element first.")
    run = start([second], "append", old["revision"])
    with pytest.raises(SourceError, match="REVISION_IN_PROGRESS"):
        start([second], "competing", old["revision"])
    result = execute()
    assert result.status == "succeeded", result.error_code
    newest = read_knowledge_structure(
        learner.learner_id, material, run_id=result.run_id, dsn=dsn
    ).document
    assert (
        newest["schema"] == "knowledge-structure/v1" and "source_sha256" not in newest
    )
    assert (
        newest["page_count"] == 2
        and len(newest["input_binding"]["manifest"]["items"]) == 2
    )
    assert "existing_concepts" not in requests[-1]  # 獨立分析只送本批來源。
    assert {
        row[1] for section in requests[-1]["sections"] for row in section["evidence"]
    } == {2}
    assert (
        read_knowledge_structure(
            learner.learner_id, material, revision=old["revision"], dsn=dsn
        ).document
        == snapshot
    )
    assert start([second], "append", old["revision"]).run_id == run.run_id
    with pytest.raises(SourceError, match="REVISION_CONFLICT"):
        start([second], "wrong-base", old["revision"])
    evidence = next(e for e in newest["evidence"] if e["page"] == 2)
    location = resolve_evidence_source(
        learner.learner_id,
        material,
        newest["revision"],
        evidence["evidence_id"],
        dsn=dsn,
    )
    assert location["original_name"] == "B.pdf" and location["normalized_page"] == 1
    with database_session(dsn) as session:
        assert session.get(Material, material).head_revision == newest["revision"]


def test_initial_multiple_sources_freeze_order_and_then_allow_incremental_append(
    revisions,
):
    learner, _, settings, dsn, _, _, execute, _, _, requests = revisions
    material = create_draft(
        learner.learner_id, "Initial sources", "initial-many", dsn=dsn
    )

    def add(name, data, media):
        identity = upload_source(
            learner.learner_id, material, data, name, media, str(uuid4()), dsn=dsn
        )
        assert normalize_next(dsn=dsn)
        return next(
            item["normalization_id"]
            for item in read_sources(learner.learner_id, material, dsn=dsn)["sources"]
            if item["source_id"] == identity
        )

    a = add("A.pdf", pdf("A stack follows last in first out order."), "application/pdf")
    b = add("B.txt", b"A queue follows first in first out order.", "text/plain")
    start = lambda ids, key, base=None: create_revision(
        learner.learner_id, material, ids, key, settings, base_revision=base, dsn=dsn
    )
    run = start([b, a], "mixed-initial")
    with pytest.raises(SourceError, match="IDEMPOTENCY_CONFLICT"):
        start([a, b], "mixed-initial")
    c = add("C.txt", b"A tree consists of a root and child nodes.", "text/plain")
    before_calls = len(requests)
    result = execute()
    assert result.status == "succeeded", result.error_code
    document = read_knowledge_structure(
        learner.learner_id, material, run_id=result.run_id, dsn=dsn
    ).document
    assert [
        item["original_name"] for item in document["input_binding"]["manifest"]["items"]
    ] == ["B.txt", "A.pdf"]
    assert {
        row[1]
        for request in requests[before_calls:]
        for section in request["sections"]
        for row in section["evidence"]
    } == {1, 2}
    for page, name in [(1, "B.txt"), (2, "A.pdf")]:
        evidence = next(item for item in document["evidence"] if item["page"] == page)
        location = resolve_evidence_source(
            learner.learner_id,
            material,
            document["revision"],
            evidence["evidence_id"],
            dsn=dsn,
        )
        assert location["original_name"] == name and location["normalized_page"] == 1
    assert start([b, a], "mixed-initial").run_id == run.run_id
    with database_session(dsn) as session:
        assert session.get(Material, material).head_revision == document["revision"]
    start([c], "after-initial-many", document["revision"])
    before_calls = len(requests)
    appended = execute()
    assert appended.status == "succeeded", appended.error_code
    assert {
        row[1]
        for request in requests[before_calls:]
        for section in request["sections"]
        for row in section["evidence"]
    } == {3}


def test_initial_multiple_sources_reject_unready_or_foreign_members_without_partial_run(
    revisions,
):
    from runtime.storage.tables import MaterialProcessingRun

    learner, other_material, settings, dsn, _, _, _, _, _, _ = revisions
    material = create_draft(
        learner.learner_id, "Unready initial", "unready-many", dsn=dsn
    )
    upload_source(
        learner.learner_id,
        material,
        pdf("A stack follows last in first out order."),
        "A.pdf",
        "application/pdf",
        "a",
        dsn=dsn,
    )
    assert normalize_next(dsn=dsn)
    upload_source(
        learner.learner_id,
        material,
        b"Queue uses FIFO.",
        "B.txt",
        "text/plain",
        "b",
        dsn=dsn,
    )
    a, b = read_sources(learner.learner_id, material, dsn=dsn)["sources"]
    foreign = read_sources(learner.learner_id, other_material, dsn=dsn)["sources"][0][
        "normalization_id"
    ]
    for member in (b["normalization_id"], foreign):
        with pytest.raises(SourceError, match="SOURCE_NOT_READY"):
            create_revision(
                learner.learner_id,
                material,
                [a["normalization_id"], member],
                str(uuid4()),
                settings,
                dsn=dsn,
            )
    with database_session(dsn) as session:
        assert (
            session.scalar(
                select(MaterialProcessingRun).where(
                    MaterialProcessingRun.material_id == material
                )
            )
            is None
        )
        assert (
            session.scalar(
                select(MaterialSourceSet).where(
                    MaterialSourceSet.material_id == material
                )
            )
            is None
        )
        assert session.get(Material, material).head_revision is None


def test_run_only_cancel_retains_head_and_unreferenced_old_map_is_pruned_on_success(
    revisions,
):
    learner, material, settings, dsn, add, start, execute, r1, old, _ = revisions
    second = add("B.pdf", "A queue removes the first inserted element first.")
    run = start([second], "cancel", old["revision"])
    cancelled = request_material_processing_cancellation(
        learner.learner_id, run.run_id, update_only=True, dsn=dsn
    )
    assert cancelled.status == "cancelled"
    assert (
        request_material_processing_cancellation(
            learner.learner_id, run.run_id, update_only=True, dsn=dsn
        )
        == cancelled
    )
    assert (
        read_knowledge_structure(
            learner.learner_id, material, revision=old["revision"], dsn=dsn
        ).document
        == old
    )
    start([second], "retry", old["revision"])
    result = execute()
    assert result.status == "succeeded", result.error_code
    with database_session(dsn) as session:
        assert (
            session.scalar(
                select(KnowledgeStructure).where(
                    KnowledgeStructure.material_id == material,
                    KnowledgeStructure.structure_revision == old["revision"],
                )
            )
            is None
        )
    assert start([second], "cancel", old["revision"]).run_id == run.run_id


def test_research_base_revision_is_retained_after_append(revisions):
    from backend.tests.research_fixtures import create_confirmed_research
    from runtime.research import research
    from runtime.storage.knowledge_structures import _prune_unreferenced_structures

    learner, material, settings, dsn, add, start, execute, _, old, _ = revisions
    work = create_confirmed_research(
        learner.learner_id, material, "補充佇列", "keep-base", dsn=dsn
    )
    second = add("B.pdf", "A queue removes the first inserted element first.")
    start([second], "append", old["revision"])
    result = execute()
    assert result.status == "succeeded", result.error_code
    assert (
        read_knowledge_structure(
            learner.learner_id, material, revision=old["revision"], dsn=dsn
        ).document
        == old
    )
    research.delete(learner.learner_id, work["research_id"], dsn=dsn)
    with database_session(dsn) as session:
        head = session.get(Material, material).head_revision
        _prune_unreferenced_structures(session, learner.learner_id, material, head)
        session.flush()
        assert (
            session.scalar(
                select(KnowledgeStructure).where(
                    KnowledgeStructure.material_id == material,
                    KnowledgeStructure.structure_revision == old["revision"],
                )
            )
            is None
        )


def test_late_upload_does_not_change_frozen_input_and_duplicate_bytes_are_rejected(
    revisions,
):
    learner, material, settings, dsn, add, start, execute, r1, old, _ = revisions
    second = add("B.pdf", "Queue content.")
    run = start([second], "frozen", old["revision"])
    third = add("C.pdf", "Separate late upload content.")
    with database_session(dsn) as session:
        frozen = deepcopy(
            session.get(MaterialSourceSet, run.input_source_set_id).manifest
        )
    assert len(frozen["items"]) == 2
    result = execute()
    assert result.status == "succeeded", result.error_code
    document = read_knowledge_structure(
        learner.learner_id, material, run_id=result.run_id, dsn=dsn
    ).document
    assert [
        item["original_name"] for item in document["input_binding"]["manifest"]["items"]
    ] == ["A.pdf", "B.pdf"]
    assert (
        next(
            s
            for s in read_sources(learner.learner_id, material, dsn=dsn)["sources"]
            if s["normalization_id"] == third
        )["included"]
        is False
    )
    from runtime.storage.artifacts import open_verified_artifact

    original_id = next(
        s["original_artifact_id"]
        for s in read_sources(learner.learner_id, material, dsn=dsn)["sources"]
        if s["original_name"] == "B.pdf"
    )
    with open_verified_artifact(learner.learner_id, original_id, dsn=dsn) as stream:
        same_bytes = stream.file.read()
    with pytest.raises(SourceError, match="DUPLICATE_SOURCE"):
        upload_source(
            learner.learner_id,
            material,
            same_bytes,
            "renamed.pdf",
            "application/pdf",
            "duplicate-bytes",
            dsn=dsn,
        )


def test_cancel_during_publishing_rejects_late_result(revisions, monkeypatch):
    learner, material, settings, dsn, add, start, execute, r1, old, _ = revisions
    import runtime.materials.material_processing as processing

    actual = processing.publish_knowledge_structure
    second = add("B.pdf", "Queue content.")
    run = start([second], "cancel-publication", old["revision"])

    def cancel_first(*args, **kwargs):
        request_material_processing_cancellation(
            learner.learner_id, run.run_id, update_only=True, dsn=dsn
        )
        return actual(*args, **kwargs)

    monkeypatch.setattr(processing, "publish_knowledge_structure", cancel_first)
    assert execute().status == "cancelled"
    with database_session(dsn) as session:
        assert session.get(Material, material).head_revision == old["revision"]


@pytest.mark.parametrize("failure_stage", ["construction", "publication"])
def test_retry_after_completed_analysis_reuses_saved_results_without_model_or_ocr(
    revisions, monkeypatch, failure_stage
):
    import json
    from runtime.storage.analysis_archive import _material_directory
    from pdf_evidence import material_pipeline
    import runtime.materials.material_processing as processing

    learner, material, settings, dsn, add, start, execute, _, old, requests = revisions
    second = add("B.pdf", "A queue removes the first inserted element first.")
    run = start([second], "finish-failure", old["revision"])

    def fail(*_args, **_kwargs):
        raise ValueError("KNOWLEDGE_STRUCTURE_INVALID")

    with monkeypatch.context() as patch:
        patch.setattr(
            material_pipeline if failure_stage == "construction" else processing,
            "build_structure_draft"
            if failure_stage == "construction"
            else "publish_knowledge_structure",
            fail,
        )
        failed = execute()
    assert failed.status == "failed"
    if failure_stage == "construction":
        assert failed.error_code == "KNOWLEDGE_STRUCTURE_INVALID"
    directory = _material_directory(learner.learner_id, material) / run.run_id.hex
    saved = json.loads((directory / "checkpoint.json").read_bytes())["data"]
    assert saved["cursor"] == len(saved["context"]["evidence"])
    assert (
        len(list(directory.glob("blocks/*/complete.json"))) == 1
        and (directory / "failure.json").is_file()
    )
    calls_before = len(requests)

    def no_extraction(*_args, **_kwargs):
        raise AssertionError("Completed Evidence must be reused")

    monkeypatch.setattr(material_pipeline, "_page_evidence", no_extraction)
    monkeypatch.setattr(
        processing,
        "runtime_preflight",
        lambda *_: (_ for _ in ()).throw(
            AssertionError("Completed analysis must not require an online model")
        ),
    )
    monkeypatch.setattr(
        material_pipeline,
        "semantic_client",
        lambda: (_ for _ in ()).throw(
            AssertionError("Completed analysis must not create a model client")
        ),
    )
    retry = start([second], "finish-retry", old["revision"])
    result = execute()
    assert result.status == "succeeded", result.error_code
    assert len(requests) == calls_before, (
        "Retry called the model again for completed analysis"
    )
    completed = _material_directory(learner.learner_id, material) / retry.run_id.hex
    assert json.loads((completed / "completion.json").read_bytes())[
        "reused_from_run"
    ] == str(run.run_id)
    assert not (completed / "checkpoint.json").exists()
    assert not (directory / "checkpoint.json").exists(), (
        "已被成功接續的 checkpoint 不再需要保留"
    )
    assert (
        len(list(directory.glob("blocks/*/complete.json"))) == 1
        and (directory / "failure.json").is_file()
    )


def test_checkpoint_write_failure_stops_before_model_and_corrupt_checkpoint_never_restarts_silently(
    revisions, monkeypatch
):
    import json
    from runtime.storage.analysis_archive import (
        AnalysisArchive,
        AnalysisArchiveError,
        _material_directory,
    )
    from pdf_evidence import material_pipeline

    learner, material, settings, dsn, add, start, execute, _, old, requests = revisions
    second = add("B.pdf", "A queue removes the first inserted element first.")
    start([second], "cannot-save", old["revision"])
    before = len(requests)
    with monkeypatch.context() as patch:
        patch.setattr(
            AnalysisArchive,
            "save_checkpoint",
            lambda *_: (_ for _ in ()).throw(
                AnalysisArchiveError("ANALYSIS_ARTIFACT_WRITE_FAILED")
            ),
        )
        failed = execute()
    assert (
        failed.error_code == "ANALYSIS_ARTIFACT_WRITE_FAILED"
        and len(requests) == before
    )
    run = start([second], "save-before-construction", old["revision"])
    with monkeypatch.context() as patch:
        patch.setattr(
            material_pipeline,
            "build_structure_draft",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(
                ValueError("KNOWLEDGE_STRUCTURE_INVALID")
            ),
        )
        assert execute().error_code == "KNOWLEDGE_STRUCTURE_INVALID"
    path = (
        _material_directory(learner.learner_id, material)
        / run.run_id.hex
        / "checkpoint.json"
    )
    saved = json.loads(path.read_text())
    saved["data"]["cursor"] = 0
    path.write_text(json.dumps(saved))
    before = len(requests)
    start([second], "corrupt-retry", old["revision"])
    rejected = execute()
    assert (
        rejected.error_code == "ANALYSIS_CHECKPOINT_INVALID" and len(requests) == before
    )


def test_retry_without_usable_added_claims_reuses_evidence_but_retries_semantics(
    revisions, monkeypatch
):
    from pdf_evidence import material_pipeline
    import runtime.materials.material_processing as processing

    learner, material, settings, dsn, add, start, execute, _, old, requests = revisions
    with pymupdf.open() as document:
        document.new_page().insert_text(
            (72, 72), "A queue removes the first inserted element first."
        )
        document.new_page().insert_text(
            (72, 72), "A binary tree has left and right child nodes."
        )
        identity = upload_source(
            learner.learner_id,
            material,
            document.tobytes(),
            "B.pdf",
            "application/pdf",
            "two-pages",
            dsn=dsn,
        )
    assert normalize_next(dsn=dsn)
    second = next(
        item["normalization_id"]
        for item in read_sources(learner.learner_id, material, dsn=dsn)["sources"]
        if item["source_id"] == identity
    )
    monkeypatch.setattr(
        material_pipeline,
        "material_request_fits",
        lambda _client, _lock, request, **kwargs: sum(
            len(section["evidence"]) for section in request["sections"]
        )
        <= 1,
    )
    start([second], "no-added-claims", old["revision"])
    with monkeypatch.context() as patch:
        patch.setattr(
            processing,
            "analyze_material",
            lambda *args, **kwargs: material_pipeline.analyze_material(
                *args,
                **kwargs,
                semantic_call=lambda *_a, **_kw: {"concepts": [], "relations": []},
            ),
        )
        assert execute().error_code == "NO_USABLE_ADDED_CONTENT"
    before = len(requests)
    monkeypatch.setattr(
        material_pipeline,
        "_page_evidence",
        lambda *_a, **_kw: (_ for _ in ()).throw(
            AssertionError("Saved Evidence must be reused")
        ),
    )
    start([second], "retry-empty-semantics", old["revision"])
    result = execute()
    assert result.status == "succeeded", result.error_code
    assert len(requests) == before + 2


@pytest.mark.parametrize("append", [False, True])
def test_retry_api_reuses_exact_frozen_order_and_ignores_later_uploads(
    revisions, closed_loop, monkeypatch, append
):
    from fastapi.testclient import TestClient
    from pdf_evidence import material_pipeline
    import runtime.api.app as api

    learner, old_material, settings, dsn, _, _, execute, _, old, requests = revisions
    material = (
        old_material
        if append
        else create_draft(learner.learner_id, "Initial retry", "initial-retry", dsn=dsn)
    )

    def add(name, text):
        identity = upload_source(
            learner.learner_id,
            material,
            pdf(text),
            name,
            "application/pdf",
            name,
            dsn=dsn,
        )
        assert normalize_next(dsn=dsn)
        return next(
            s["normalization_id"]
            for s in read_sources(learner.learner_id, material, dsn=dsn)["sources"]
            if s["source_id"] == identity
        )

    b = add("B.pdf", "A queue removes the first inserted element first.")
    c = add("C.pdf", "A binary tree has left and right child nodes.")
    original = create_revision(
        learner.learner_id,
        material,
        [c, b],
        "frozen-failed",
        settings,
        base_revision=old["revision"] if append else None,
        dsn=dsn,
    )
    with monkeypatch.context() as patch:
        patch.setattr(
            material_pipeline,
            "build_structure_draft",
            lambda *_a, **_kw: (_ for _ in ()).throw(
                ValueError("KNOWLEDGE_STRUCTURE_INVALID")
            ),
        )
        assert execute().status == "failed"
    add("D.pdf", "A later source must not silently join the retry.")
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
    client.cookies.set("studydy_session", closed_loop[-1])
    route = f"/v1/material-processing-runs/{original.run_id}/retry"
    headers = {"Origin": "http://127.0.0.1:4173", "Idempotency-Key": "retry-frozen"}
    assert (
        client.post(route, json={"unexpected": True}, headers=headers).status_code
        == 400
    )
    saved = client.get(f"/v1/material-processing-runs/{original.run_id}").json()
    assert saved["analysis_saved"] is True
    response = client.post(route, headers=headers)
    assert response.status_code == 202, response.text
    assert response.json()["source_names"] == list(original.source_names)
    before = len(requests)
    result = execute()
    assert result.status == "succeeded", result.error_code
    assert len(requests) == before
    # base 的完整 KS 可能已清理，重播仍須由保留的 run／SourceSet metadata 成立。
    replay = client.post(route, headers=headers)
    assert (
        replay.status_code == 202
        and replay.json()["run_id"] == response.json()["run_id"]
    )
    document = read_knowledge_structure(
        learner.learner_id, material, run_id=result.run_id, dsn=dsn
    ).document
    names = [
        item["original_name"] for item in document["input_binding"]["manifest"]["items"]
    ]
    assert names == (["A.pdf", "C.pdf", "B.pdf"] if append else ["C.pdf", "B.pdf"])


def test_retry_continues_at_failed_block_then_cleans_checkpoints_and_keeps_call_outputs(
    revisions, monkeypatch
):
    from pdf_evidence import material_pipeline
    from runtime.infra.semantic_service import SemanticServiceError
    from runtime.storage.analysis_archive import _material_directory
    from runtime.materials.material_discard import request_material_discard
    import runtime.materials.material_processing as processing

    learner, material, settings, dsn, _, start, execute, _, old, _ = revisions
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 72), "A queue removes the first inserted element first.")
        page.insert_text((72, 180), "A binary tree has left and right child nodes.")
        identity = upload_source(
            learner.learner_id,
            material,
            doc.tobytes(),
            "Two blocks.pdf",
            "application/pdf",
            "two-blocks",
            dsn=dsn,
        )
    assert normalize_next(dsn=dsn)
    source = next(
        item
        for item in read_sources(learner.learner_id, material, dsn=dsn)["sources"]
        if item["source_id"] == identity
    )
    monkeypatch.setattr(
        material_pipeline,
        "material_request_fits",
        lambda _client, _lock, request, **kwargs: sum(
            len(section["evidence"]) for section in request["sections"]
        )
        <= 1,
    )
    calls = []
    fail_later = True

    def semantic(_client, **kwargs):
        rows = [
            row
            for section in kwargs["request"]["sections"]
            for row in section["evidence"]
        ]
        assert len(rows) == 1
        handle = rows[0][0]
        calls.append(handle)
        if fail_later and len(calls) > 1:
            raise SemanticServiceError("SEMANTIC_SERVICE_UNAVAILABLE")
        return {
            "concepts": [
                {
                    "l": f"項目 {handle}",
                    "a": [],
                    "c": [{"m": "教材說明了這個概念。", "s": [handle]}],
                }
            ],
            "relations": [],
        }

    monkeypatch.setattr(
        processing,
        "analyze_material",
        lambda *args, **kwargs: material_pipeline.analyze_material(
            *args, **kwargs, semantic_call=semantic
        ),
    )
    start([source["normalization_id"]], "mid-page-failure", old["revision"])
    # 暫時性失敗先自動接續一次，第二次失敗才停下。
    assert execute().status == "pending"
    failed = execute()
    assert (
        failed.status == "failed" and failed.completed_pages == failed.total_pages == 2
    )
    completed_handle = calls[0]
    failed_handle = calls[-1]
    assert completed_handle != failed_handle
    before = len(calls)
    fail_later = False

    def no_extraction(*_args, **_kwargs):
        raise AssertionError("Retry must use saved page Evidence")

    monkeypatch.setattr(material_pipeline, "_page_evidence", no_extraction)
    start([source["normalization_id"]], "mid-page-retry", old["revision"])
    result = execute()
    assert result.status == "succeeded", result.error_code
    assert calls[before:] == [failed_handle]
    assert calls.count(completed_handle) == 1
    directory = _material_directory(learner.learner_id, material)
    assert not (directory / failed.run_id.hex / "checkpoint.json").exists()
    assert not (directory / result.run_id.hex / "checkpoint.json").exists()
    assert (
        len(list((directory / failed.run_id.hex).glob("blocks/*/complete.json"))) == 1
    )
    # 只在使用者明確刪除整份教材時，連同該教材的分析保存資料清除。
    assert request_material_discard(learner.learner_id, material, dsn=dsn) == "removed"
    assert not directory.exists()


def test_empty_update_never_replaces_head(revisions, monkeypatch):
    from pdf_evidence import material_pipeline
    import runtime.materials.material_processing as processing

    learner, material, settings, dsn, add, start, execute, r1, old, _ = revisions
    # 失敗的追加不能清掉已發布來源集合的 head。
    second = add("B.pdf", "A new source requiring review.")
    run = start([second], "review", old["revision"])

    def semantics(*_args, **_kwargs):
        return {
            "concepts": [{"l": "缺少支持", "a": [], "c": [{"m": None, "s": [999999]}]}],
            "relations": [],
        }

    monkeypatch.setattr(
        processing,
        "analyze_material",
        lambda *args, **kw: material_pipeline.analyze_material(
            *args, **kw, semantic_call=semantics
        ),
    )
    result = execute()
    assert result.status == "failed"
    assert result.error_code == "NO_USABLE_ADDED_CONTENT"
    assert result.output_binding is None
    with database_session(dsn) as session:
        assert session.get(Material, material).head_revision == old["revision"]
        assert (
            session.scalar(
                select(KnowledgeStructure).where(
                    KnowledgeStructure.run_id == run.run_id
                )
            )
            is None
        )
    assert (
        read_knowledge_structure(
            learner.learner_id, material, revision=old["revision"], dsn=dsn
        ).document
        == old
    )


def test_quality_notices_promote_new_content_and_do_not_block_the_next_append(
    revisions, monkeypatch
):
    from pdf_evidence import material_pipeline
    import runtime.materials.material_processing as processing

    learner, material, settings, dsn, add, start, execute, r1, old, _ = revisions
    seed_study_session(learner, material, old["revision"], "saved-study", dsn=dsn)
    usual_analysis = processing.analyze_material
    second = add("B.pdf", "The queue capacity is 42 elements.")
    start([second], "append-with-notices", old["revision"])

    def semantics(_client, **kwargs):
        request = kwargs["request"]
        if "localization" in request:
            return {
                key: "佇列容量為" + "".join(item["literals"]) + "。"
                for key, item in request["localization"].items()
            }
        handle = request["sections"][0]["evidence"][0][0]
        return {
            "concepts": [
                {
                    "l": "佇列",
                    "a": [],
                    "c": [
                        {"m": "佇列容量為 42 個元素。", "s": [handle]},
                        {"m": None, "s": [999999]},
                    ],
                }
            ],
            "relations": [
                {
                    "s": 0,
                    "t": 1,
                    "k": "prerequisite",
                    "r": "缺少端點",
                    "e": [handle],
                    "c": 1,
                }
            ],
        }

    monkeypatch.setattr(
        processing,
        "analyze_material",
        lambda *args, **kw: material_pipeline.analyze_material(
            *args, **kw, semantic_call=semantics
        ),
    )
    result = execute()
    assert result.status == "partial", result.error_code
    second_doc = read_knowledge_structure(
        learner.learner_id, material, run_id=result.run_id, dsn=dsn
    ).document
    assert second_doc["status"]["quality"] == "needs_review"
    assert set(second_doc["status"]["reason_codes"]) == {
        "CLAIMS_REJECTED",
        "RELATIONS_REJECTED",
    }
    assert len(second_doc["concepts"]) == 2
    assert (
        "42"
        in next(c for c in second_doc["concepts"] if c["label"] == "佇列")["claims"][0][
            "text"
        ]
    )
    with database_session(dsn) as session:
        assert session.get(Material, material).head_revision == second_doc["revision"]

    # 第二次回應沒有新增品質問題；舊提示仍保留，但不得卡住再次追加。
    monkeypatch.setattr(processing, "analyze_material", usual_analysis)
    third = add("C.pdf", "A tree traversal visits each node in the tree.")
    start([third], "append-after-notices", second_doc["revision"])
    next_result = execute()
    assert next_result.status == "partial", next_result.error_code
    third_doc = read_knowledge_structure(
        learner.learner_id, material, run_id=next_result.run_id, dsn=dsn
    ).document
    assert third_doc["status"] == second_doc["status"]
    assert len(third_doc["concepts"]) == 3 and third_doc["page_count"] == 3
    with database_session(dsn) as session:
        assert session.get(Material, material).head_revision == third_doc["revision"]
        assert (
            session.scalar(
                select(KnowledgeStructure).where(
                    KnowledgeStructure.structure_revision == second_doc["revision"]
                )
            )
            is None
        )
    assert (
        read_knowledge_structure(
            learner.learner_id, material, revision=old["revision"], dsn=dsn
        ).document
        == old
    )


def test_racing_append_and_changed_order_never_seal_two_operations(revisions):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    learner, material, settings, dsn, add, start, execute, r1, old, _ = revisions
    b = add("B.pdf", "Second source content.")
    c = add("C.pdf", "Third source content.")
    barrier = Barrier(2)

    def attempt(key):
        barrier.wait()
        try:
            return start([b, c], key, old["revision"])
        except SourceError as error:
            return str(error)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, ["left", "right"]))
    assert (
        sum(
            isinstance(result, str) and result == "REVISION_IN_PROGRESS"
            for result in results
        )
        == 1
    )
    winner = next(result for result in results if not isinstance(result, str))
    winning_key = "left" if not isinstance(results[0], str) else "right"
    with pytest.raises(SourceError, match="IDEMPOTENCY_CONFLICT"):
        start([c, b], winning_key, old["revision"])
    assert start([b, c], winning_key, old["revision"]).run_id == winner.run_id


def test_stale_worker_token_cannot_fail_or_publish_another_claim(revisions):
    from dataclasses import replace

    learner, material, settings, dsn, add, start, execute, r1, old, requests = revisions
    second = add("B.pdf", "Second source content.")
    run = start([second], "fencing", old["revision"])
    claim = claim_next_material_processing_run(dsn=dsn)
    before = len(requests)
    result = execute_claimed_material_processing_run(
        replace(claim, worker_token=uuid4()), settings, dsn=dsn
    )
    assert result.status == "running" and len(requests) == before
    assert (
        execute_claimed_material_processing_run(claim, settings, dsn=dsn).status
        == "succeeded"
    )


def test_worker_renews_lease_while_semantic_call_is_waiting(revisions, monkeypatch):
    from datetime import datetime, UTC, timedelta
    from threading import Event, current_thread
    from runtime.storage.tables import MaterialProcessingRun
    import runtime.materials.material_processing as processing

    learner, material, settings, dsn, add, start, execute, _, old, _ = revisions
    second = add("B.pdf", "A queue removes the first inserted element first.")
    run = start([second], "long-analysis", old["revision"])
    actual_analysis = processing.analyze_material
    actual_check = processing._check_cancellation
    renewed = Event()
    transient_failures = []
    monkeypatch.setattr(processing, "_LEASE_HEARTBEAT_SECONDS", 0.05)

    def observe(*args, **kwargs):
        if current_thread().name == "studydy-material-lease" and not transient_failures:
            transient_failures.append(True)
            raise processing.MaterialProcessingError("MATERIAL_RUN_STORAGE_FAILED")
        actual_check(*args, **kwargs)
        if current_thread().name == "studydy-material-lease":
            renewed.set()

    monkeypatch.setattr(processing, "_check_cancellation", observe)

    def waiting_analysis(*args, **kwargs):
        with database_session(dsn) as session:
            session.get(MaterialProcessingRun, run.run_id).lease_expires_at = (
                datetime.now(UTC) + timedelta(seconds=5)
            )
        renewed.clear()
        assert renewed.wait(2), "Worker did not renew its lease during the model call"
        with database_session(dsn) as session:
            assert session.get(
                MaterialProcessingRun, run.run_id
            ).lease_expires_at > datetime.now(UTC) + timedelta(minutes=5)
        assert processing.recover_interrupted_material_runs(dsn=dsn) == 0
        return actual_analysis(*args, **kwargs)

    monkeypatch.setattr(processing, "analyze_material", waiting_analysis)
    result = execute()
    assert result.status == "succeeded", result.error_code
    assert transient_failures == [True]


def test_failed_initial_source_can_be_removed_and_reuploaded_without_rewriting_history(
    revisions, monkeypatch
):
    import psycopg
    from runtime.infra.material_runtime import MaterialAnalysisError
    import runtime.materials.material_processing as processing
    from runtime.sources.source_normalization import (
        remove_staged_source,
        retry_normalization,
    )
    from runtime.storage.database import connect_database
    from runtime.storage.materials import read_material_library
    from runtime.storage.artifacts import open_verified_artifact
    from runtime.storage.tables import MaterialSource

    learner, _, settings, dsn, _, _, execute, _, _, _ = revisions
    owner = learner.learner_id
    material = create_draft(owner, "Failed initial recovery", "failed-initial", dsn=dsn)
    data = pdf("A stack removes the last inserted element first.")
    source = upload_source(
        owner, material, data, "initial.pdf", "application/pdf", "first-file", dsn=dsn
    )
    assert normalize_next(dsn=dsn)
    (original,) = read_sources(owner, material, dsn=dsn)["sources"]
    run = create_revision(
        owner,
        material,
        [original["normalization_id"]],
        "initial-run",
        settings,
        dsn=dsn,
    )
    with pytest.raises(SourceError, match="SOURCE_IN_USE"):
        remove_staged_source(owner, material, source, dsn=dsn)
    with monkeypatch.context() as patch:

        def fail(*args, **kwargs):
            raise MaterialAnalysisError(
                "SEMANTIC_OUTPUT_INVALID"
            )  # 截斷已改為可自動重試

        patch.setattr(processing, "analyze_material", fail)
        assert execute().status == "failed"
    with database_session(dsn) as session:
        snapshot = deepcopy(
            session.get(MaterialSourceSet, run.input_source_set_id).manifest
        )
    remove_staged_source(owner, material, source, dsn=dsn)
    remove_staged_source(owner, material, source, dsn=dsn)
    assert read_sources(owner, material, dsn=dsn)["sources"] == []
    assert (
        next(
            item
            for item in read_material_library(owner, dsn=dsn)
            if item["material_id"] == material
        )["source_count"]
        == 0
    )
    with open_verified_artifact(
        owner, original["original_artifact_id"], dsn=dsn
    ) as stored:
        assert stored.file.read() == data
    with database_session(dsn) as session:
        assert session.get(MaterialSource, source).removed_at is not None
        assert (
            session.get(MaterialSourceSet, run.input_source_set_id).manifest == snapshot
        )
    with connect_database(dsn) as connection:
        # 繞過來源 API 直接寫入，驗證資料庫仍能阻擋修改已綁定的來源。
        with pytest.raises(
            psycopg.errors.RaiseException, match="IMMUTABLE_SOURCE_BINDING"
        ):
            with connection.transaction():
                connection.execute(
                    "UPDATE material_sources SET original_name=%s WHERE source_id=%s",
                    ("tampered.pdf", source),
                )
    with pytest.raises(SourceError, match="SOURCE_NOT_READY"):
        create_revision(
            owner,
            material,
            [original["normalization_id"]],
            "removed-input",
            settings,
            dsn=dsn,
        )
    with pytest.raises(SourceError, match="RESOURCE_NOT_FOUND"):
        retry_normalization(owner, material, original["normalization_id"], dsn=dsn)
    with pytest.raises(SourceError, match="RESOURCE_NOT_FOUND"):
        upload_source(
            owner,
            material,
            data,
            "initial.pdf",
            "application/pdf",
            "first-file",
            dsn=dsn,
        )
    replacement = upload_source(
        owner, material, data, "initial.pdf", "application/pdf", "new-file", dsn=dsn
    )
    assert replacement != source
    assert normalize_next(dsn=dsn)
    (current,) = read_sources(owner, material, dsn=dsn)["sources"]
    create_revision(
        owner,
        material,
        [current["normalization_id"]],
        "replacement-run",
        settings,
        dsn=dsn,
    )
    assert execute().status == "succeeded"
    with pytest.raises(SourceError, match="SOURCE_IN_USE"):
        remove_staged_source(owner, material, replacement, dsn=dsn)


def test_staged_source_removal_is_owned_and_keeps_published_sources(revisions):
    from runtime.sources.source_normalization import remove_staged_source
    from runtime.storage.artifacts import open_verified_artifact
    from runtime.storage.artifacts import ArtifactError

    learner, material, settings, dsn, add, start, execute, r1, old, _ = revisions
    addition = add("staged.pdf", "Unsealed staging content.")
    sources = read_sources(learner.learner_id, material, dsn=dsn)["sources"]
    staged = next(
        source for source in sources if source["normalization_id"] == addition
    )
    published = next(source for source in sources if source["included"])
    with pytest.raises(SourceError, match="RESOURCE_NOT_FOUND"):
        remove_staged_source(uuid4(), material, staged["source_id"], dsn=dsn)
    with pytest.raises(SourceError, match="SOURCE_IN_USE"):
        remove_staged_source(
            learner.learner_id, material, published["source_id"], dsn=dsn
        )
    remove_staged_source(learner.learner_id, material, staged["source_id"], dsn=dsn)
    remove_staged_source(learner.learner_id, material, staged["source_id"], dsn=dsn)
    with pytest.raises(ArtifactError, match="ARTIFACT_NOT_AVAILABLE"):
        with open_verified_artifact(
            learner.learner_id, staged["original_artifact_id"], dsn=dsn
        ):
            pass
    assert len(read_sources(learner.learner_id, material, dsn=dsn)["sources"]) == 1
    assert (
        read_knowledge_structure(
            learner.learner_id, material, revision=old["revision"], dsn=dsn
        ).document
        == old
    )


def test_card_set_multisource_references_remain_exact_after_new_head(revisions):
    """圖卡經正式發布的合成雙來源，分別回查檔案、原始頁與 Evidence 區塊。"""
    from backend.tests.cards_test_support import (
        finish as finish_cards,
        response as card_response,
    )
    from runtime.cards.card_sets import create_card_set, read_card_study
    from backend.tests.product_fixtures import product_snapshot

    learner, material, _, dsn, add, start, execute, _, original, _ = revisions
    second = add("B.pdf", "A queue removes the first inserted element first.")
    start([second], "cards-two-sources", original["revision"])
    result = execute()
    assert result.status == "succeeded", result.error_code
    structure = read_knowledge_structure(
        learner.learner_id, material, run_id=result.run_id, dsn=dsn
    )
    saved = create_card_set(
        learner.learner_id,
        material,
        structure.document["revision"],
        "雙來源卡組",
        [c["concept_id"] for c in structure.view["concepts"]],
        "cards-multisource",
        dsn=dsn,
    )
    third = add("C.pdf", "A tree contains parent nodes and child nodes.")
    start([third], "cards-new-head", structure.document["revision"])
    assert execute().status == "succeeded"
    finish_cards(dsn, card_response)
    before = product_snapshot(dsn)
    deck = read_card_study(learner.learner_id, saved["card_set_id"], dsn=dsn)
    assert not deck["is_current_revision"]
    fields = ("concept_id", "label", "claims")
    cards = deck["batch"]["cards"]
    assert [{k: card[k] for k in fields} for card in cards] == [
        {k: concept[k] for k in fields} for concept in structure.view["concepts"]
    ]
    locations = {}
    for card in cards:
        for claim in card["claims"]:
            for evidence in claim["evidence"]:
                location = resolve_evidence_source(
                    learner.learner_id,
                    material,
                    deck["knowledge_structure_revision"],
                    evidence["evidence_id"],
                    dsn=dsn,
                )
                assert location["normalized_page"] == evidence["normalized_page"] == 1
                assert location["original_name"] == evidence["source_name"]
                assert evidence["source_locator"]["block_id"]
                locations[location["original_name"]] = location["preview_url"]
    assert set(locations) == {"A.pdf", "B.pdf"}
    assert locations["A.pdf"] != locations["B.pdf"]
    assert product_snapshot(dsn) == before


@pytest.mark.parametrize("failure_stage", ["second_source", "context"])
def test_retry_reuses_evidence_before_semantic_checkpoint_and_preserves_bindings(
    revisions, monkeypatch, failure_stage
):
    import json
    from pdf_evidence import material_pipeline
    from runtime.api.models import project_material_run
    from runtime.storage.analysis_archive import _material_directory

    learner, material, settings, dsn, add, start, execute, _, old, requests = revisions
    second = add("B.pdf", "A queue removes the first inserted element first.")
    third = add("C.pdf", "A tree contains parent and child nodes.")
    failed_run = start([second, third], "evidence-failure", old["revision"])
    before_calls = len(requests)
    actual = material_pipeline.extract_page
    extracted = []

    def extract(document, digest, number):
        extracted.append(digest)
        if failure_stage == "second_source" and len(extracted) == 2:
            raise RuntimeError("synthetic process interruption")
        return actual(document, digest, number)

    with monkeypatch.context() as patch:
        patch.setattr(material_pipeline, "extract_page", extract)
        if failure_stage == "context":
            patch.setattr(
                material_pipeline,
                "build_document_context",
                lambda *a, **k: (_ for _ in ()).throw(
                    ValueError("synthetic invalid context")
                ),
            )
        failed = execute()
    assert failed.status == "failed" and len(requests) == before_calls
    assert failed.error_code == (
        "DOCUMENT_EVIDENCE_INVALID"
        if failure_stage == "context"
        else "MATERIAL_ANALYSIS_FAILED"
    )
    directory = (
        _material_directory(learner.learner_id, material) / failed_run.run_id.hex
    )
    assert not (directory / "checkpoint.json").exists()
    saved = {
        p.name: json.loads(p.read_text())["data"]
        for p in (directory / "evidence").glob("page-*.json")
    }
    assert len(saved) == (2 if failure_stage == "context" else 1)
    assert project_material_run(failed).analysis_saved
    retried = []
    monkeypatch.setattr(
        material_pipeline,
        "extract_page",
        lambda *args: (retried.append(args[1]), actual(*args))[1],
    )
    retry = start([second, third], "evidence-retry", old["revision"])
    complete = execute()
    assert complete.status == "succeeded", complete.error_code
    assert len(retried) == (0 if failure_stage == "context" else 1)
    document = read_knowledge_structure(
        learner.learner_id, material, run_id=complete.run_id, dsn=dsn
    ).document
    assert len(document["input_binding"]["manifest"]["items"]) == 3
    assert {e["page"] for e in document["evidence"]} == {1, 2, 3}
    for page in saved.values():
        for block in page["evidence_blocks"]:
            assert any(e["exact_text"] == block["text"] for e in document["evidence"])
    finished = _material_directory(learner.learner_id, material) / retry.run_id.hex
    assert (
        not (directory / "evidence").exists() and not (finished / "evidence").exists()
    )
    assert json.loads((finished / "completion.json").read_text())[
        "evidence_reused_from_runs"
    ] == [str(failed_run.run_id)]


def test_corrupt_page_checkpoint_fails_closed_without_extraction(
    revisions, monkeypatch
):
    import json
    from pdf_evidence import material_pipeline
    from runtime.storage.analysis_archive import _material_directory

    learner, material, settings, dsn, add, start, execute, _, old, requests = revisions
    second = add("B.pdf", "A queue removes the first inserted element first.")
    failed_run = start([second], "cache-context-failure", old["revision"])
    with monkeypatch.context() as patch:
        patch.setattr(
            material_pipeline,
            "build_document_context",
            lambda *a, **k: (_ for _ in ()).throw(ValueError("invalid context")),
        )
        assert execute().status == "failed"
    path = next(
        (
            _material_directory(learner.learner_id, material)
            / failed_run.run_id.hex
            / "evidence"
        ).glob("*.json")
    )
    saved = json.loads(path.read_text())
    saved["data"]["page_number"] = 99
    path.write_text(json.dumps(saved))
    before = len(requests)
    monkeypatch.setattr(
        material_pipeline,
        "extract_page",
        lambda *a: pytest.fail("corrupt cache must not trigger extraction"),
    )
    start([second], "cache-corrupt-retry", old["revision"])
    result = execute()
    assert (
        result.error_code == "ANALYSIS_CHECKPOINT_INVALID" and len(requests) == before
    )


def test_evidence_only_checkpoint_is_skipped_after_runtime_change(
    revisions, monkeypatch
):
    import json
    from pdf_evidence import material_pipeline
    from runtime.storage.analysis_archive import _material_directory

    learner, material, settings, dsn, add, start, execute, _, old, requests = revisions
    second = add("B.pdf", "A queue removes the first inserted element first.")
    failed_run = start([second], "runtime-cache-failure", old["revision"])
    with monkeypatch.context() as patch:
        patch.setattr(
            material_pipeline,
            "build_document_context",
            lambda *a, **k: (_ for _ in ()).throw(ValueError("invalid context")),
        )
        assert execute().status == "failed"
    directory = (
        _material_directory(learner.learner_id, material) / failed_run.run_id.hex
    )
    assert not (directory / "checkpoint.json").exists()
    saved = {
        p.relative_to(directory): p.read_bytes()
        for p in directory.rglob("*")
        if p.is_file()
    }
    before = len(requests)
    settings["runtime_lock"]["ocr"]["prompt"] += " Changed OCR policy."
    actual = material_pipeline.extract_page
    extracted = []
    monkeypatch.setattr(
        material_pipeline,
        "extract_page",
        lambda *args: (extracted.append(args[2]), actual(*args))[1],
    )
    retry = start([second], "runtime-cache-retry", old["revision"])
    result = execute()
    assert result.status == "succeeded", result.error_code
    assert len(requests) == before + 1 and extracted == [1]
    assert {
        p.relative_to(directory): p.read_bytes()
        for p in directory.rglob("*")
        if p.is_file()
    } == saved
    completed = _material_directory(learner.learner_id, material) / retry.run_id.hex
    receipt = json.loads((completed / "completion.json").read_text())
    assert (
        receipt["reused_from_run"] is None
        and receipt["evidence_reused_from_runs"] == []
    )
