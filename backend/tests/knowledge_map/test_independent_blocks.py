"""正式八路子圖、乱序保存及舊進度接續，不呼叫模型。

對象：knowledge_map.independent_blocks 與 pdf_evidence.semantic_blocks 的排程、結果保存和接續。
環境：不需資料庫，檢查點使用記憶體替身。
"""

from copy import deepcopy
from dataclasses import asdict
from threading import Barrier, Event, Lock
import json
from pathlib import Path
import time

import pytest

from knowledge_map.structure import build_document_context, SemanticState
from knowledge_map.independent_blocks import (
    block_request,
    block_schema,
    project_block,
    merge_block,
)
from pdf_evidence.semantic_blocks import analyze_blocks
from content_identity import canonical_sha256
from runtime.infra.material_runtime import validate_runtime_lock
from runtime.infra.local_ai_config import _runtime_lock
from runtime.infra.material_runtime import runtime_binding, same_material_runtime
from runtime.infra.semantic_service import SemanticServiceError
from backend.tests.structure_fixtures import _page, _block
from backend.tests.block_analysis_test_support import BlockArchive, run
from backend.tests.pdf_evidence_test_support import Client, _pdf, _request, _settings


def context(count=8):
    return build_document_context(
        [
            _page(
                1,
                [_block(1, i, "paragraph", f"Fact number {i}.") for i in range(count)],
            )
        ],
        page_count=1,
    )


def response(kwargs):
    handle = kwargs["request"]["sections"][0]["evidence"][0][0]
    return {
        "concepts": [
            {
                "l": f"概念 {handle}",
                "a": [],
                "c": [
                    {
                        "m": "來源重點："
                        + kwargs["request"]["sections"][0]["evidence"][0][3],
                        "s": [handle],
                    }
                ],
            }
        ],
        "relations": [],
    }


def test_eight_calls_are_parallel_and_global_state_has_no_key_collisions():
    gate = Barrier(8)
    mutex = Lock()
    active = 0
    peak = 0

    def call(client, **kwargs):
        nonlocal active, peak
        with mutex:
            active += 1
            peak = max(peak, active)
        gate.wait(timeout=10)
        result = response(kwargs)
        if result["concepts"][0]["l"] == "概念 0":
            time.sleep(0.04)
        with mutex:
            active -= 1
        return result

    state = SemanticState()
    progress = {"cursor": 0, "semantic_calls": 0, "ranges": []}
    archive = BlockArchive()
    snapshots = []
    run(context(), state, progress, archive, call, snapshots=snapshots)
    assert (
        peak == 8
        and active == 0
        and progress == {"cursor": 8, "semantic_calls": 8, "ranges": []}
    )
    assert len(state.concepts) == len(archive.responses) == 8
    assert any(s["progress"]["ranges"] for s in snapshots)


def test_small_material_that_fits_one_request_is_split_to_use_all_lanes():
    def analyze(delay):
        gate = Barrier(8)
        calls = []

        def call(client, **kwargs):
            rows = kwargs["request"]["sections"][0]["evidence"]
            calls.append(len(rows))
            gate.wait(timeout=10)
            time.sleep(delay(rows[0][0]))
            return response(kwargs)

        state = SemanticState()
        progress = {"cursor": 0, "semantic_calls": 0, "ranges": []}
        analyze_blocks(
            context(16),
            state,
            progress,
            lock=_runtime_lock(),
            fits=lambda r: True,
            semantic_call=call,
            archive=BlockArchive(),
            checkpoint=lambda: None,
            report=lambda *_: None,
            check_cancel=lambda: None,
        )
        assert calls == [2] * 8 and progress["cursor"] == 16
        return state

    # 反轉完成順序，同一份教材應組出相同的全域狀態。
    forward = analyze(lambda handle: handle * 0.003)
    backward = analyze(lambda handle: (16 - handle) * 0.003)
    assert forward == backward


def test_failed_gap_resume_does_not_repeat_completed_out_of_order_blocks():
    archive = BlockArchive()
    state = SemanticState()
    progress = {"cursor": 0, "semantic_calls": 0, "ranges": []}
    gate = Barrier(8)
    first_attempt = set()
    mutex = Lock()

    def call(client, **kwargs):
        handle = kwargs["request"]["sections"][0]["evidence"][0][0]
        with mutex:
            new = handle not in first_attempt
            first_attempt.add(handle)
        # 先讓所有首次請求進場再使第一塊失敗，才能留下後續已完成區塊供重跑。
        if new:
            gate.wait(timeout=10)
        if handle == 0:
            raise SemanticServiceError("SEMANTIC_RESPONSE_INVALID")
        return response(kwargs)

    with pytest.raises(SemanticServiceError):
        run(context(), state, progress, archive, call)
    assert (
        progress["cursor"] == 0
        and len(progress["ranges"]) == 7
        and len(state.concepts) == 7
    )
    before = deepcopy(state)
    calls = []

    def resumed(client, **kwargs):
        calls.append(kwargs["request"]["sections"][0]["evidence"][0][0])
        return response(kwargs)

    run(context(), state, progress, archive, resumed)
    assert (
        calls == [0]
        and progress["cursor"] == 8
        and progress["ranges"] == []
        and len(state.concepts) == 8
    )
    assert all(state.concepts[k] == v for k, v in before.concepts.items())


def test_localization_calls_are_counted_and_completed_result_is_reusable():
    ctx = build_document_context(
        [_page(1, [_block(1, 0, "paragraph", "The mass of the object is 5 kg.")])],
        page_count=1,
    )
    calls = []

    def model(client, **kwargs):
        request = kwargs["request"]
        calls.append(request)
        if "localization" in request:
            token = next(iter(request["localization"]["claim_0_0"]["literals"]))
            return {"label_0": "質量", "claim_0_0": "物體質量為" + token + "。"}
        return {
            "concepts": [
                {"l": "Mass", "a": [], "c": [{"m": "質量為6 kg。", "s": [0]}]}
            ],
            "relations": [],
        }

    state = SemanticState()
    progress = {"cursor": 0, "semantic_calls": 0, "ranges": []}
    archive = BlockArchive()
    run(ctx, state, progress, archive, model)
    assert len(calls) == progress["semantic_calls"] == 2
    assert state.literal_repairs == 0
    assert (
        next(iter(state.concepts.values()))["claims"][0]["text"] == "物體質量為5 kg。"
    )
    assert next(iter(archive.responses.values()))["call_number"] == 2

    def forbidden(*_, **__):
        raise AssertionError("completed localization replayed")

    restored = SemanticState()
    resumed = {"cursor": 0, "semantic_calls": 0, "ranges": []}
    run(ctx, restored, resumed, archive, forbidden)
    assert restored == state and resumed["semantic_calls"] == 2


def test_cancellation_drains_all_eight_inflight_calls():
    stop = Event()
    gate = Barrier(8)
    mutex = Lock()
    active = 0

    class Cancelled(RuntimeError):
        pass

    def check():
        if stop.is_set():
            raise Cancelled()

    def call(client, **kwargs):
        nonlocal active
        with mutex:
            active += 1
        try:
            gate.wait(timeout=10)
            stop.set()
            kwargs["cancellation_check"]()
            raise AssertionError("cancellation ignored")
        finally:
            with mutex:
                active -= 1

    with pytest.raises(Cancelled):
        run(
            context(),
            SemanticState(),
            {"cursor": 0, "semantic_calls": 0, "ranges": []},
            BlockArchive(),
            call,
            check,
        )
    assert active == 0


def test_saved_state_and_cursor_are_preserved_while_only_remaining_blocks_run():
    ctx = context(10)
    state = SemanticState(
        concepts={"saved": {"label": "Saved", "aliases": [], "claims": []}}
    )
    old = deepcopy(state)
    calls = []

    def call(client, **kwargs):
        calls.append(kwargs["request"]["sections"][0]["evidence"][0][0])
        return response(kwargs)

    p = {"cursor": 7, "semantic_calls": 251, "ranges": []}
    run(ctx, state, p, BlockArchive(), call)
    assert (
        sorted(calls) == [7, 8, 9] and state.concepts["saved"] == old.concepts["saved"]
    )
    assert p["cursor"] == 10 and p["semantic_calls"] == 254


def test_local_schema_and_projection_keep_source_and_endpoint_boundaries():
    ctx = context(2)
    bundle = {
        "sections": [
            {**ctx["sections"][0], "evidence_ids": [ctx["evidence"][0]["evidence_id"]]}
        ],
        "evidence": ctx["evidence"][:1],
    }
    schema = block_schema([0])
    assert "k" not in schema["properties"]["concepts"]["items"]["properties"]
    assert schema["properties"]["relations"]["items"]["properties"]["e"]["items"][
        "enum"
    ] == [0]
    result = {
        "concepts": [
            {"l": "概念", "a": [], "c": [{"m": None, "s": [0]}, {"m": None, "s": [1]}]}
        ],
        "relations": [
            {
                "s": 0,
                "t": 99,
                "k": "contrast",
                "r": "Unknown endpoint",
                "e": [0],
                "c": 0.9,
            }
        ],
    }
    a = project_block(ctx, bundle, "first", result)
    b = project_block(ctx, bundle, "second", result)
    assert a.rejected_claims == a.rejected_relations == 1 and not set(a.concepts) & set(
        b.concepts
    )
    merge_block(a, b)
    assert len(a.concepts) == 2
    with pytest.raises(ValueError, match="ANALYSIS_CHECKPOINT_INVALID"):
        merge_block(a, b)


@pytest.mark.parametrize("length,expected", [(4096, True), (4097, False)])
def test_independent_budget_counts_source_tokens_not_json_chars(
    monkeypatch, length, expected
):
    from runtime.infra import semantic_service as service

    monkeypatch.setattr(
        service,
        "_token_count",
        lambda client, service, messages, *args: 900
        + sum(
            len(e[3])
            for section in json.loads(
                messages[-1]["content"].split("\nINPUT:\n", 1)[1]
            )["sections"]
            for e in section["evidence"]
        ),
    )
    request = {
        "sections": [
            {
                "evidence": [
                    [0, 1, "paragraph", "a" * (length - 1)],
                    [1, 1, "paragraph", "b"],
                ]
            }
        ]
    }
    assert service.material_request_fits(None, _runtime_lock(), request) is expected


def test_unprocessed_oversized_block_is_reported_only_after_prior_jobs_are_saved():
    ctx = context(3)
    archive = BlockArchive()
    state = SemanticState()
    p = {"cursor": 0, "semantic_calls": 0, "ranges": []}

    def fits(r):
        rows = [e for s in r["sections"] for e in s["evidence"]]
        return len(rows) == 1 and rows[0][0] < 2

    with pytest.raises(ValueError, match="SEMANTIC_INPUT_TOO_LARGE"):
        analyze_blocks(
            ctx,
            state,
            p,
            lock=_runtime_lock(),
            fits=fits,
            semantic_call=lambda client, **kwargs: response(kwargs),
            archive=archive,
            checkpoint=lambda: None,
            report=lambda *_: None,
            check_cancel=lambda: None,
        )
    assert p["cursor"] == 2 and p["ranges"] == [] and len(archive.responses) == 2


def test_pipeline_restores_checkpoint_without_extracting_completed_pdf(
    tmp_path, monkeypatch
):
    from pdf_evidence import material_pipeline as pipeline
    from knowledge_map.semantic_projection import apply_semantic_response

    ctx = context(10)
    state = SemanticState()
    bundle = {
        "sections": [
            {**ctx["sections"][0], "evidence_ids": [ctx["evidence"][0]["evidence_id"]]}
        ],
        "evidence": ctx["evidence"][:1],
    }
    apply_semantic_response(
        {
            "concepts": [
                {"k": "old", "l": "Old", "a": [], "c": [{"m": None, "s": [0]}]}
            ],
            "relations": [],
        },
        context=ctx,
        bundle=bundle,
        state=state,
    )
    saved = {
        "context": ctx,
        "state": asdict(state),
        "cursor": 7,
        "semantic_calls": 251,
        "ocr_calls": 4,
        "complete": False,
        "source_sha256": "1" * 64,
        "evidence_duration_ms": 1,
        "semantic_duration_ms": 2,
    }

    class Checkpoint(BlockArchive):
        def load_checkpoint(self):
            return deepcopy(saved)

        def save_checkpoint(self, value):
            self.saved = deepcopy(value)

    archive = Checkpoint()
    source = tmp_path / "source.pdf"
    _pdf(source, 1)
    settings = _settings(tmp_path)
    settings["runtime_lock"] = _runtime_lock()
    monkeypatch.setattr(
        pipeline,
        "collect_source_set",
        lambda *_a, **_k: (_ for _ in ()).throw(
            AssertionError("must reuse saved Evidence")
        ),
    )
    calls = []

    def call(client, **kwargs):
        assert "existing_concepts" not in kwargs["request"]
        calls.extend(e[0] for s in kwargs["request"]["sections"] for e in s["evidence"])
        return response(kwargs)

    result = pipeline.analyze_material(
        [_request(source)],
        {"source_set_digest": "1" * 64},
        settings,
        client=Client(),
        analysis_archive=archive,
        semantic_call=call,
    )
    # 10 個區塊按 8 路分攤成每批最多 2 個，剩餘的 7～9 分兩批並行。
    assert sorted(calls) == [7, 8, 9]
    assert (
        archive.saved["state"]["concepts"]["old"] == saved["state"]["concepts"]["old"]
    )
    assert archive.saved["cursor"] == 10 and archive.saved["complete"]
    assert (
        result["metrics"]["ocr_calls"] == 4
        and result["metrics"]["semantic_calls"] == 253
    )


def test_confirmed_learning_scope_is_bound_only_to_sources_in_the_block():
    ctx = context(2)
    ctx["source_pages"] = [
        {"page": 1, "source_id": "selected-source", "normalized_page": 1}
    ]
    scope = {
        "title": "HTTP cache",
        "goals": ["Explain caching without CDN configuration"],
        "topics": ["max-age and ETag"],
    }
    ctx["learning_scopes"] = {
        "selected-source": scope,
        "other-source": {"topics": ["Unrelated"]},
    }
    request = block_request(
        ctx, {"evidence": ctx["evidence"], "sections": ctx["sections"]}
    )
    assert request["learning_scopes"] == {"selected-source": scope}
    assert "excluded" in request["source_policy"]


def test_checkpoint_json_roundtrip_keeps_model_input_byte_identical():
    ctx = context(2)
    ctx["source_pages"] = [
        {"page": 1, "source_id": "selected-source", "normalized_page": 7}
    ]
    original = json.dumps(ctx, ensure_ascii=False)
    before = block_request(
        ctx, {"evidence": ctx["evidence"], "sections": ctx["sections"]}
    )
    restored = json.loads(json.dumps(ctx, ensure_ascii=False, sort_keys=True))
    after = block_request(
        restored, {"evidence": restored["evidence"], "sections": restored["sections"]}
    )
    assert json.dumps(after, ensure_ascii=False) == json.dumps(
        before, ensure_ascii=False
    )
    assert after["source_pages"] == ctx["source_pages"]
    assert json.dumps(ctx, ensure_ascii=False) == original


def test_new_learning_scope_cannot_reuse_an_old_semantic_checkpoint_and_legacy_digest_stays_stable():
    from types import SimpleNamespace
    from runtime.storage.analysis_archive import (
        _checkpoint_input_digest,
        _same_analysis_inputs,
    )

    old = SimpleNamespace(
        source_artifact_id="a",
        input_source_set_id="b",
        base_revision="old",
        runtime_binding={},
        learning_scopes={},
    )
    expected = canonical_sha256(
        {
            "source_artifact_id": "a",
            "source_set_id": "b",
            "base_revision": "old",
            "runtime_binding": {},
        }
    )
    assert _checkpoint_input_digest(old) == expected
    changed = SimpleNamespace(
        **{
            **old.__dict__,
            "learning_scopes": {
                "source": {"goals": ["Do not cover CDN configuration"]}
            },
        }
    )
    assert _checkpoint_input_digest(changed) != expected
    assert not _same_analysis_inputs(old, changed)
