"""整卡設計的持久進度、來源、快取與失敗重試；模型回應均為合成測試資料。

對象：runtime.cards 的卡組工作佇列、來源約束及生成結果發布。
環境：持久生成案例需隔離 PostgreSQL，純邏輯案例可離線執行。
"""

from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest
import backend.tests.product_fixtures as fixtures
from backend.tests.cards_test_support import create, finish, response
from backend.tests.product_fixtures import closed_loop
from runtime.cards import card_generation, card_sets
from runtime.storage.tables import CardSet
from runtime.storage.database import database_session
from runtime.storage.knowledge_structures import read_knowledge_structure


pytestmark = pytest.mark.integration


@pytest.fixture
def multiple_concepts(monkeypatch, request):
    def structure(run_id, source_sha256, lock, **kwargs):
        context = fixtures.build_document_context(
            [fixtures._page(source_sha256)], page_count=1
        )
        state = fixtures.SemanticState()
        fixtures.apply_semantic_response(
            {
                "concepts": [
                    {
                        "k": f"stack{i}",
                        "l": f"Stack {i}",
                        "a": [],
                        "c": [{"m": None, "s": [0]}],
                    }
                    for i in range(3)
                ],
                "relations": [],
            },
            context=context,
            bundle={"sections": context["sections"], "evidence": context["evidence"]},
            state=state,
        )
        return fixtures.build_knowledge_structure(
            context,
            state,
            source_sha256=source_sha256,
            run_id=run_id,
            produced_at="2026-09-05T00:00:00+00:00",
            runtime_lock_sha256=fixtures.canonical_sha256(lock),
            model_id=lock["semantic_service"]["model_id"],
            model_revision=lock["semantic_service"]["revision"],
            semantic_calls=1,
            ocr_calls=0,
        )

    monkeypatch.setattr(fixtures, "_structure", structure)
    return request.getfixturevalue("closed_loop")


@pytest.mark.parametrize("rejected_index", [0, 1, 2])
def test_rejected_concept_is_recorded_and_other_cards_publish(
    multiple_concepts, rejected_index
):
    owner, material, _, document, dsn, _ = multiple_concepts
    selected = [c["concept_id"] for c in document["concepts"]]
    rejected = document["concepts"][rejected_index]
    identity = card_sets.create_card_set(
        owner.learner_id,
        material.material_id,
        document["revision"],
        "部分可用",
        selected,
        "partial",
        dsn=dsn,
    )["card_set_id"]

    def call(path, body):
        if (
            "design" in body["request"]
            and body["request"]["concept"] == rejected["label"]
        ):
            return {
                "supported": False,
                "core_preserved": True,
                "issues": ["來源不支持此關係"],
            }
        return response(path, body)

    finish(dsn, call)
    passed = [c for c in selected if c != rejected["concept_id"]]
    view = card_sets.read_card_study(owner.learner_id, identity, dsn=dsn)
    assert view["card_count"] == 2
    assert [c["concept_id"] for c in view["navigation"]] == passed
    assert [c["concept_id"] for c in view["batch"]["cards"]] == passed
    assert view["batch"]["total"] == 2
    assert (
        card_sets.generation_status(owner.learner_id, identity, dsn=dsn)["status"]
        == "ready"
    )
    with database_session(dsn) as db:
        row = db.get(CardSet, identity)
        assert row.concept_ids == passed
        assert row.generation["selected_concept_ids"] == selected
        assert row.generation["skipped"] == {
            rejected["concept_id"]: {
                "error_code": "CARD_DESIGN_REVIEW_FAILED",
                "issues": ["來源不支持此關係"],
            }
        }
        assert set(row.page_counts) == set(passed)


def test_legacy_review_failure_retry_keeps_passed_cards_and_continues(
    multiple_concepts,
):
    owner, material, _, document, dsn, _ = multiple_concepts
    selected = [c["concept_id"] for c in document["concepts"]]
    identity = card_sets.create_card_set(
        owner.learner_id,
        material.material_id,
        document["revision"],
        "接續舊失敗",
        selected,
        "legacy-failure",
        dsn=dsn,
    )["card_set_id"]
    for _ in range(5):
        assert card_generation.step(dsn=dsn, call=response)
    with database_session(dsn) as db:
        row = db.get(CardSet, identity)
        state = deepcopy(row.generation)
        saved = deepcopy(state["results"])
        assert list(saved) == selected[:1]
        assert state["current"]["concept_id"] == selected[1]
        state["current"].update(repair_attempts=1, feedback=["來源不支持此關係"])
        state.update(stage="designing", error_code="CARD_DESIGN_REVIEW_FAILED")
        row.generation, row.status = state, "failed"
    card_sets.generation_status(owner.learner_id, identity, retry=True, dsn=dsn)

    def remaining_only(path, body):
        assert body["request"]["concept"] == document["concepts"][2]["label"]
        return response(path, body)

    finish(dsn, remaining_only)
    with database_session(dsn) as db:
        row = db.get(CardSet, identity)
        assert row.status == "ready" and row.concept_ids == [selected[0], selected[2]]
        assert row.generation["results"][selected[0]] == saved[selected[0]]
        assert selected[1] in row.generation["skipped"]


def test_durable_design_cache_counts_and_original_sources(closed_loop):
    owner, material, _, document, dsn, _ = closed_loop
    identity = create(closed_loop)
    original = read_knowledge_structure(
        owner.learner_id, material.material_id, revision=document["revision"], dsn=dsn
    ).view["concepts"]
    assert card_generation.step(dsn=dsn, call=response)
    assert (
        card_sets.generation_status(owner.learner_id, identity, dsn=dsn)["stage"]
        == "designing"
    )
    assert card_generation.step(dsn=dsn, call=response)
    assert (
        card_sets.generation_status(owner.learner_id, identity, dsn=dsn)["stage"]
        == "checking"
    )
    finish(dsn, response)
    view = card_sets.read_card_study(owner.learner_id, identity, dsn=dsn)
    assert view["card_count"] == 1 and view["navigation"][0]["page_count"] == 1
    card = view["batch"]["cards"][0]
    assert card["claims"] == original[0]["claims"]
    assert card["design"]["pages"][0]["takeaway"]["claim_ids"] == [
        c["claim_id"] for c in card["claims"]
    ]
    assert card["design"]["pages"][0]["takeaway"]["evidence_ids"]
    cached = create(closed_loop, "cached")
    finish(dsn, response)
    assert card_sets.generation_status(owner.learner_id, cached, dsn=dsn)["cached"] == 1


def test_invalid_design_concept_is_skipped_and_other_cards_publish(multiple_concepts):
    owner, material, _, document, dsn, _ = multiple_concepts
    selected = [c["concept_id"] for c in document["concepts"]]
    bad = document["concepts"][0]
    identity = card_sets.create_card_set(
        owner.learner_id,
        material.material_id,
        document["revision"],
        "設計不合格",
        selected,
        "invalid-design",
        dsn=dsn,
    )["card_set_id"]

    def call(path, body):
        result = response(path, body)
        if (
            "pages" in body["schema"]["properties"]
            and body["request"]["concept"] == bad["label"]
        ):
            result["pages"][0]["blocks"][0]["source_refs"] = [99]
        return result

    finish(dsn, call)
    assert (
        card_sets.generation_status(owner.learner_id, identity, dsn=dsn)["status"]
        == "ready"
    )
    with database_session(dsn) as db:
        row = db.get(CardSet, identity)
        assert row.concept_ids == selected[1:]
        assert list(row.generation["skipped"]) == [bad["concept_id"]]
        assert (
            row.generation["skipped"][bad["concept_id"]]["error_code"]
            == "CARD_DESIGN_INVALID"
        )
        assert (
            "source_refs" in row.generation["skipped"][bad["concept_id"]]["issues"][0]
        )


def test_all_designs_invalid_stays_failed(closed_loop):
    owner, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop)

    def call(path, body):
        result = response(path, body)
        if "pages" in body["schema"]["properties"]:
            result["pages"][0]["blocks"][0]["source_refs"] = [99]
        return result

    finish(dsn, call)
    progress = card_sets.generation_status(owner.learner_id, identity, dsn=dsn)
    assert (
        progress["status"] == "failed"
        and progress["error_code"] == "CARD_DESIGN_INVALID"
    )


def test_review_failure_stays_failed_and_retry_receives_feedback(closed_loop):
    owner, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop)

    def reject(path, body):
        if "pages" in body["schema"]["properties"]:
            return response(path, body)
        return {
            "supported": False,
            "core_preserved": False,
            "issues": ["遺失必要的適用條件"],
        }

    finish(dsn, reject)
    progress = card_sets.generation_status(owner.learner_id, identity, dsn=dsn)
    assert progress["status"] == "failed" and progress["completed"] == 0
    assert progress["error_code"] == "CARD_DESIGN_REVIEW_FAILED"
    card_sets.generation_status(owner.learner_id, identity, retry=True, dsn=dsn)

    def retry(path, body):
        if "pages" in body["schema"]["properties"]:
            assert body["request"]["previous_issues"] == ["遺失必要的適用條件"]
        return response(path, body)

    finish(dsn, retry)
    assert (
        card_sets.generation_status(owner.learner_id, identity, dsn=dsn)["status"]
        == "ready"
    )


def test_invalid_reference_repair_uses_candidate_and_records_actual_calls(closed_loop):
    owner, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop)
    attempts = 0

    def call(path, body):
        nonlocal attempts
        result = response(path, body)
        if "pages" in body["schema"]["properties"]:
            attempts += 1
            if attempts == 1:
                result["pages"][0]["blocks"][0]["source_refs"] = [99]
            else:
                assert "source_refs" in body["request"]["previous_issues"][0]
                assert body["request"]["previous_design"]["pages"][0]["blocks"][0][
                    "source_refs"
                ] == [99]
        return result

    finish(dsn, call)
    assert (
        card_sets.generation_status(owner.learner_id, identity, dsn=dsn)["status"]
        == "ready"
    )
    with database_session(dsn) as db:
        state = db.get(CardSet, identity).generation
        assert state["calls"] == 3
        assert next(iter(state["results"].values()))["repair_attempts"] == 1


def test_repair_uses_current_issues_and_latest_failed_candidate(closed_loop):
    owner, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop)
    attempts = 0

    def call(path, body):
        nonlocal attempts
        if "pages" not in body["schema"]["properties"]:
            return {
                "supported": False,
                "core_preserved": False,
                "issues": ["不可改變限制程度"],
            }
        attempts += 1
        value = response(path, body)
        if attempts == 2:
            assert body["request"]["previous_design"] == value
            value["pages"][0]["blocks"][0]["source_refs"] = [99]
        return value

    finish(dsn, call)
    assert (
        card_sets.generation_status(owner.learner_id, identity, dsn=dsn)["status"]
        == "failed"
    )
    card_sets.generation_status(owner.learner_id, identity, retry=True, dsn=dsn)

    def repair(path, body):
        if "pages" in body["schema"]["properties"]:
            request = body["request"]
            assert len(request["previous_issues"]) == 1
            assert "source_refs" in request["previous_issues"][0]
            assert request["previous_design"]["pages"][0]["blocks"][0][
                "source_refs"
            ] == [99]
        return response(path, body)

    finish(dsn, repair)
    assert (
        card_sets.generation_status(owner.learner_id, identity, dsn=dsn)["status"]
        == "ready"
    )


def test_provider_switch_does_not_mix_semantic_model_results(closed_loop, monkeypatch):
    owner, _, _, _, dsn, _ = closed_loop
    original = card_generation.configured_lock()
    previous = deepcopy(original)
    previous["semantic_service"]["revision"] = "a" * 40
    monkeypatch.setattr(card_generation, "configured_lock", lambda: previous)
    identity = create(closed_loop)
    monkeypatch.setattr(card_generation, "configured_lock", lambda: original)
    finish(
        dsn,
        lambda *_: (_ for _ in ()).throw(
            AssertionError("must not call a different provider")
        ),
    )
    assert (
        card_sets.generation_status(owner.learner_id, identity, dsn=dsn)["error_code"]
        == "CARD_PROVIDER_CHANGED"
    )
    identity = create(closed_loop, key="current-provider")
    finish(dsn, response)
    design = card_sets.read_card_study(owner.learner_id, identity, dsn=dsn)["batch"][
        "cards"
    ][0]["design"]
    assert design["provider"]["api_protocol"] == "openai-chat-completions/v1"


def test_late_model_response_cannot_restore_deleted_card(closed_loop):
    owner, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop)

    def deleted(path, body):
        card_sets.delete_card_set(owner.learner_id, identity, dsn=dsn)
        return response(path, body)

    finish(dsn, deleted)
    assert card_sets.list_card_sets(owner.learner_id, dsn=dsn)["card_sets"] == []


def test_expired_lease_reclaims_and_deleted_set_cannot_publish(closed_loop):
    owner, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop)
    old = card_generation._claim(dsn)
    with database_session(dsn) as db:
        db.get(CardSet, identity).lease_expires_at = datetime.now(UTC) - timedelta(
            seconds=1
        )
    current = card_generation._claim(dsn)
    assert current["token"] != old["token"]
    card_generation._save(old, {"stage": "complete"}, "ready", dsn)
    assert (
        card_sets.generation_status(owner.learner_id, identity, dsn=dsn)["status"]
        == "running"
    )
    card_sets.delete_card_set(owner.learner_id, identity, dsn=dsn)
    card_generation._save(current, {"stage": "complete"}, "ready", dsn)
    with database_session(dsn) as db:
        row = db.get(CardSet, identity)
        assert row.deleted_at is not None and row.generation == {}


def test_unserializable_new_state_fails_with_saved_progress_and_usage(
    closed_loop, monkeypatch
):
    _, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop)

    def malformed(claim, state, *_):
        state["unserializable"] = "\x00"
        state["calls"] = 1
        state["estimated_input_tokens"] = 123
        state["saved_output_tokens"] = 45

    monkeypatch.setattr(card_generation, "_advance", malformed)
    assert card_generation.step(dsn=dsn)
    with database_session(dsn) as db:
        row = db.get(CardSet, identity)
        assert row.status == "failed" and row.lease_token is None
        assert row.generation["stage"] == "preparing"
        assert (
            row.generation["results"] == {} and "unserializable" not in row.generation
        )
        assert row.generation["error_code"] == "CARD_GENERATION_FAILED"
        assert row.generation["calls"] == 1
        assert row.generation["estimated_input_tokens"] == 123
        assert row.generation["saved_output_tokens"] == 45
