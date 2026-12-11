"""Checkpoint 依發布交易清理；內容品質提示不影響工作是否需要接續。

對象：runtime.materials.material_processing 的發布交易與 runtime.storage.analysis_archive。
環境：需隔離 PostgreSQL。
"""

import json
from pathlib import Path

import pytest

from pdf_evidence import material_pipeline
import runtime.materials.material_processing as processing
from runtime.api.models import project_material_run
from runtime.storage.analysis_archive import (
    AnalysisArchiveError,
    _material_directory,
    reconcile_published_checkpoints,
)
from runtime.storage.knowledge_structures import read_knowledge_structure
from backend.tests.product_fixtures import product_snapshot, closed_loop
from backend.tests.source_revision_test_support import revisions


pytestmark = pytest.mark.integration


def _review_semantics(monkeypatch, reject_claim):
    calls = []

    def semantic(_client, **kwargs):
        request = kwargs["request"]
        calls.append(request)
        handle = request["sections"][0]["evidence"][0][0]
        return {
            "concepts": [
                {
                    "l": "佇列",
                    "a": [],
                    "c": [{"m": "佇列會先移除最早加入的元素。", "s": [handle]}]
                    + (
                        [{"m": "沒有來源的敘述。", "s": [999999]}]
                        if reject_claim
                        else []
                    ),
                }
            ],
            "relations": [],
        }

    def analyze(*args, **kwargs):
        return material_pipeline.analyze_material(
            *args, **kwargs, semantic_call=semantic
        )

    monkeypatch.setattr(processing, "analyze_material", analyze)
    return calls


@pytest.mark.parametrize("reject_claim", [False, True])
def test_published_checkpoint_is_removed_even_when_quality_needs_review(
    revisions, monkeypatch, reject_claim
):
    learner, material, _, dsn, add, start, execute, _, old, _ = revisions
    calls = _review_semantics(monkeypatch, reject_claim)
    archives = []
    factory = processing.AnalysisArchive

    def capture(*args, **kwargs):
        archive = factory(*args, **kwargs)
        archives.append(archive)
        return archive

    monkeypatch.setattr(processing, "AnalysisArchive", capture)
    second = add("B.pdf", "A queue removes the first inserted element first.")
    run = start([second], "review-cleanup", old["revision"])
    result = execute()
    assert result.status == ("partial" if reject_claim else "succeeded")
    assert result.error_code is None
    document = read_knowledge_structure(
        learner.learner_id,
        material,
        run_id=run.run_id,
        dsn=dsn,
    ).document
    if reject_claim:
        assert "CLAIMS_REJECTED" in document["status"]["reason_codes"]
        assert document["status"]["quality"] == "needs_review"

    directory = _material_directory(learner.learner_id, material) / run.run_id.hex
    checkpoint = directory / "checkpoint.json"
    assert not checkpoint.exists()
    assert len(list(directory.glob("blocks/*/complete.json"))) == 1
    completion = json.loads((directory / "completion.json").read_text())
    assert completion["knowledge_structure_revision"] == document["revision"]
    assert project_material_run(result).analysis_saved is False

    # 即使舊 worker token 尚在，也不能在已發布後重建 checkpoint。
    with pytest.raises(AnalysisArchiveError, match="MATERIAL_RUN_UNAVAILABLE"):
        archives[0].save_checkpoint({"late": True})
    before = product_snapshot(dsn)
    reconcile_published_checkpoints(dsn=dsn)
    assert product_snapshot(dsn) == before
    assert len(calls) == 1
    assert not checkpoint.exists()


@pytest.mark.parametrize("corrupt_checkpoint", [False, True])
def test_cleanup_failure_keeps_published_result_and_reconciles_without_model(
    revisions, monkeypatch, caplog, corrupt_checkpoint
):
    learner, material, _, dsn, add, start, execute, _, old, _ = revisions
    calls = _review_semantics(monkeypatch, True)
    second = add("B.pdf", "A queue removes the first inserted element first.")
    run = start([second], "cleanup-interrupted", old["revision"])
    directory = _material_directory(learner.learner_id, material) / run.run_id.hex
    checkpoint = directory / "checkpoint.json"
    unlink = Path.unlink

    def unavailable(path, *args, **kwargs):
        if path == checkpoint:
            raise PermissionError("Synthetic cleanup failure")
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", unavailable)
        result = execute()

    assert result.status == "partial"
    assert result.error_code is None
    assert "ANALYSIS_CHECKPOINT_CLEANUP_FAILED" in caplog.text
    assert checkpoint.is_file()
    assert project_material_run(result).analysis_saved is False
    if corrupt_checkpoint:
        checkpoint.write_text("invalid saved checkpoint")

    before = product_snapshot(dsn)
    reconcile_published_checkpoints(dsn=dsn)
    assert not checkpoint.exists()
    if corrupt_checkpoint:
        assert "ANALYSIS_CHECKPOINT_METADATA_UNAVAILABLE" in caplog.text
    assert product_snapshot(dsn) == before
    assert len(calls) == 1


def test_unpublished_or_different_input_failure_keeps_its_checkpoint(
    revisions, monkeypatch
):
    learner, material, _, dsn, add, start, execute, _, old, _ = revisions
    second = add("B.pdf", "A queue removes the first inserted element first.")
    failed_run = start([second], "publication-failed", old["revision"])

    def fail_publication(*_args, **_kwargs):
        raise ValueError("Synthetic publication failure")

    with monkeypatch.context() as patch:
        patch.setattr(processing, "publish_knowledge_structure", fail_publication)
        assert execute().status == "failed"

    checkpoint = (
        _material_directory(learner.learner_id, material)
        / failed_run.run_id.hex
        / "checkpoint.json"
    )
    assert json.loads(checkpoint.read_text())["data"]["complete"] is True
    saved_checkpoint = checkpoint.read_bytes()
    reconcile_published_checkpoints(dsn=dsn)
    assert checkpoint.read_bytes() == saved_checkpoint  # 模型完成不等於資料庫發布完成。

    third = add("C.pdf", "A tree traversal visits each node in the tree.")
    start([third], "different-input-success", old["revision"])
    assert execute().status == "succeeded"
    reconcile_published_checkpoints(dsn=dsn)
    assert checkpoint.read_bytes() == saved_checkpoint
