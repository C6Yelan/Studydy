"""超額 OCR 區塊可局部接續，但不能改寫已使用來源或無限重辨識。

對象：pdf_evidence 的 OCR 復原及檢查點續接。
環境：不需資料庫，使用記憶體 archive。
"""

from copy import deepcopy

import pytest

from knowledge_map.structure import SemanticState
from pdf_evidence import material_pipeline as pipeline, ocr_recovery
from backend.tests.pdf_evidence_test_support import (
    Client,
    RecoveryArchive,
    _request,
    _settings,
    recovery_fixture_data,
)


@pytest.mark.parametrize("outcome", ["recovered", "still_oversized", "write_failure"])
def test_pipeline_recovers_only_unused_block_and_keeps_completed_batches(
    tmp_path, monkeypatch, outcome
):
    source, saved, binding = recovery_fixture_data(tmp_path)
    archive = RecoveryArchive(saved)
    original = deepcopy(saved)
    calls = []

    class OCR:
        def request(self, request, **kwargs):
            calls.append(request)
            text = (
                "復原的表格資料。"
                if outcome != "still_oversized"
                else saved["context"]["evidence"][1]["exact_text"]
            )
            return {
                "schema": "local-ocr-response/v1",
                "request_id": request["request_id"],
                "blocks": [{"type": "table", "bbox": [0, 0, 1000, 1000], "text": text}],
            }

        def close(self):
            pass

        def abort(self):
            pass

    monkeypatch.setattr(ocr_recovery, "start_ocr_process", lambda settings: OCR())
    monkeypatch.setattr(
        pipeline,
        "material_request_fits",
        lambda client, lock, request, **kwargs: all(
            len(row[3]) < 100
            for section in request["sections"]
            for row in section["evidence"]
        ),
    )
    semantics = []

    def semantic(client, **kwargs):
        semantics.append(kwargs["request"])
        return {
            "concepts": [{"l": "表格", "a": [], "c": [{"m": None, "s": [1]}]}],
            "relations": [],
        }

    if outcome == "write_failure":

        def fail(data):
            raise RuntimeError("Synthetic recovery write failure")

        archive.save_ocr_recovery = fail
    arguments = dict(client=Client(), semantic_call=semantic, analysis_archive=archive)
    if outcome == "recovered":
        result = pipeline.analyze_material(
            [_request(source)], binding, _settings(tmp_path), **arguments
        )
        assert result["metrics"]["semantic_calls"] == 76
        assert result["metrics"]["ocr_calls"] == 2
        replacement = archive.saved["context"]["evidence"][1]
        assert (
            replacement["evidence_id"]
            != original["context"]["evidence"][1]["evidence_id"]
        )
        assert (
            replacement["source_locator"]
            == original["context"]["evidence"][1]["source_locator"]
        )
        assert (
            archive.saved["state"]["concepts"]["prior"]
            == original["state"]["concepts"]["prior"]
        )
        assert (
            archive.saved["context"]["evidence"][0]
            == original["context"]["evidence"][0]
        )
        assert archive.saved["complete"] and archive.saved["cursor"] == 2
        assert archive.recoveries[0]["replacement"] == replacement
    elif outcome == "still_oversized":
        with pytest.raises(
            pipeline.MaterialAnalysisError, match="SEMANTIC_INPUT_TOO_LARGE"
        ):
            pipeline.analyze_material(
                [_request(source)], binding, _settings(tmp_path), **arguments
            )
        assert len(archive.saved["recovered_ocr_blocks"]) == 1
        assert not semantics
    else:
        with pytest.raises(RuntimeError, match="Synthetic recovery write failure"):
            pipeline.analyze_material(
                [_request(source)], binding, _settings(tmp_path), **arguments
            )
        assert archive.saved["context"] == original["context"]
        assert not semantics
    assert len(calls) == 1
    assert calls[0]["render"]["width"] < 200 and calls[0]["render"]["height"] < 200
    assert archive.original == original


def test_recovery_refuses_to_change_an_evidence_already_used_by_a_claim(
    tmp_path, monkeypatch
):
    source, saved, binding = recovery_fixture_data(tmp_path)
    evidence = saved["context"]["evidence"][1]
    state = SemanticState(**saved["state"])
    state.concepts["prior"]["claims"][0]["source_spans"][0]["evidence_id"] = evidence[
        "evidence_id"
    ]
    monkeypatch.setattr(
        ocr_recovery, "start_ocr_process", lambda _: pytest.fail("must not call OCR")
    )
    with pytest.raises(ValueError, match="SEMANTIC_INPUT_TOO_LARGE"):
        ocr_recovery.recover_ocr_block(
            evidence,
            state,
            [_request(source)],
            binding,
            _settings(tmp_path),
            lambda: None,
        )
