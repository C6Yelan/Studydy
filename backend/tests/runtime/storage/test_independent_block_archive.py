"""隔離 DB 驗證已完成子圖重用與取消後拒絕晚到結果。

對象：runtime.storage.analysis_archive 對 pdf_evidence 已完成子圖的保存與晚到結果拒絕。
"""

from copy import deepcopy

from pdf_evidence import material_pipeline
from runtime.materials import material_processing as processing
from runtime.infra.local_ai_config import _runtime_lock
from runtime.storage.analysis_archive import AnalysisArchive, _material_directory
from backend.tests.source_revision_test_support import revisions
from backend.tests.product_fixtures import closed_loop

import pytest


pytestmark = pytest.mark.integration


def fake_response(kwargs):
    h = kwargs["request"]["sections"][0]["evidence"][0][0]
    source = kwargs["request"]["sections"][0]["evidence"][0][3]
    meaning = {
        "A queue removes the first inserted item.": "佇列取出最早加入的資料。",
        "A tree connects parent and child nodes.": "樹連接父節點與子節點。",
    }[source]
    concept = {"l": f"概念 {h}", "a": [], "c": [{"m": meaning, "s": [h]}]}
    return {"concepts": [concept], "relations": []}


def analyze_with(monkeypatch, call):
    actual = material_pipeline.analyze_material
    monkeypatch.setattr(
        processing,
        "analyze_material",
        lambda *a, **kw: actual(*a, **kw, semantic_call=call),
    )
    monkeypatch.setattr(
        material_pipeline,
        "material_request_fits",
        lambda _c, _l, r, **kw: sum(len(s["evidence"]) for s in r["sections"]) <= 1,
    )


def test_validated_block_survives_checkpoint_failure_and_is_not_inferred_again(
    revisions, monkeypatch
):
    learner, material, settings, dsn, add, start, execute, _, old, _ = revisions
    b = add("B.pdf", "A queue removes the first inserted item.")
    settings["runtime_lock"]["material_semantics"] = deepcopy(
        _runtime_lock()["material_semantics"]
    )
    calls = []

    def model(client, **kwargs):
        calls.append(kwargs["request"])
        return fake_response(kwargs)

    analyze_with(monkeypatch, model)
    before = start([b], "block-saved-checkpoint-failed", old["revision"])
    original = AnalysisArchive.save_checkpoint

    def fail_after_merge(self, value):
        if value["cursor"] > 0:
            from runtime.storage.analysis_archive import AnalysisArchiveError

            raise AnalysisArchiveError("ANALYSIS_ARTIFACT_WRITE_FAILED")
        return original(self, value)

    with monkeypatch.context() as patch:
        patch.setattr(AnalysisArchive, "save_checkpoint", fail_after_merge)
        assert execute().status == "failed"
    assert len(calls) == 1
    directory = _material_directory(learner.learner_id, material) / before.run_id.hex
    assert len(list((directory / "blocks").glob("*/complete.json"))) == 1
    old_checkpoint = (directory / "checkpoint.json").read_bytes()

    def forbidden(*a, **kw):
        raise AssertionError("completed inference repeated")

    analyze_with(monkeypatch, forbidden)
    after = start([b], "reuse-completed-block", old["revision"])
    assert (directory / "checkpoint.json").read_bytes() == old_checkpoint
    result = execute()
    assert result.status in ("succeeded", "partial"), result.error_code
    assert len(calls) == 1


def test_cancelled_worker_cannot_save_late_parallel_result(revisions):
    import pytest
    from runtime.storage.analysis_archive import AnalysisArchiveError

    learner, material, settings, dsn, add, start, execute, _, old, _ = revisions
    b = add("B.pdf", "A queue removes the first inserted item.")
    run = start([b], "cancel-before-block-write", old["revision"])
    claim = processing.claim_next_material_processing_run(dsn=dsn)
    archive = AnalysisArchive(claim, dsn=dsn)
    processing.request_material_processing_cancellation(
        learner.learner_id, run.run_id, update_only=True, dsn=dsn
    )
    with pytest.raises(AnalysisArchiveError, match="MATERIAL_RUN_UNAVAILABLE"):
        archive.complete_block("a" * 64, "a" * 64, 1, {"concepts": [], "relations": []})
    assert not (archive.directory / "blocks" / ("a" * 64) / "complete.json").exists()
