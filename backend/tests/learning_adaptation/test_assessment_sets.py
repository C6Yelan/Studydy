"""單一觀念、多個重點的真 PostgreSQL／API 題組；模型使用受控回應。

對象：learning_adaptation.assessment_sets 與 runtime.workers 的背景工作。涵蓋出題排隊、觀念範圍、取消、期限及可用題目發布。
"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.tests.product_fixtures import HEADERS, ORIGIN, _app, closed_loop
from backend.tests.assessment_fixtures import (
    concept_fixture,
    create,
    finish_set,
    model_for,
    read,
)
from learning_adaptation import assessment_state
from learning_adaptation import assessment_sets as sets
from backend.tests.product_fixtures import read_answer_events
from runtime.accounts.learner_session import TrustedLearner
from runtime.materials.material_discard import request_material_discard
from runtime.storage.tables import (
    Assessment,
    AssessmentSet,
    AssessmentSetItem,
    Material,
    StudySession,
)
from runtime.storage.database import database_session


pytestmark = pytest.mark.integration


@pytest.mark.parametrize("discard", [False, True])
def test_structure_verification_does_not_hold_material_lock_and_rechecks_discard(
    closed_loop, monkeypatch, discard
):
    fixture = concept_fixture(closed_loop, 1)
    original = assessment_state._read_verified_document

    def verify(session, owner, material_id, **kwargs):
        document = original(session, owner, material_id, **kwargs)
        with database_session(fixture["dsn"]) as other:
            material = other.scalar(
                select(Material)
                .where(Material.material_id == material_id)
                .with_for_update(nowait=True)
            )
            if discard:
                material.discard_requested_at = datetime.now(UTC)
        return document

    monkeypatch.setattr(assessment_state, "_read_verified_document", verify)
    if discard:
        with pytest.raises(
            assessment_state.AssessmentSetError, match="ASSESSMENT_SET_NOT_FOUND"
        ):
            create(fixture)
    else:
        assert create(fixture)


def test_dynamic_set_covers_multiple_points_of_one_concept_and_reads_back_unchanged(
    closed_loop,
):
    count = 7
    fixture = concept_fixture(closed_loop, count)
    set_id = create(fixture)
    preparing = read(fixture, set_id)
    assert preparing["requested_count"] == count
    assert all(item["assessment"] is None for item in preparing["items"])

    finish_set(fixture)
    result = read(fixture, set_id)
    assert result["status"] == "ready"
    assert result["published_count"] == count
    assert {item["assessment"]["target_concept_id"] for item in result["items"]} == {
        fixture["concept"]["concept_id"]
    }
    assert len({item["target_claim_id"] for item in result["items"]}) == count
    before = deepcopy(result)
    assert read(fixture, set_id) == before
    for item in result["items"]:
        assert "correct_option_id" not in item["assessment"]
        assert "generation_provenance" not in item["assessment"]
        assert item["can_submit"]
        assert item["feedback"] is None


def test_partial_publish_keeps_verified_questions_and_failure_is_not_wrong(closed_loop):
    fixture = concept_fixture(closed_loop)
    set_id = create(fixture)
    calls = []
    finish_set(fixture, fail={1}, calls=calls)
    result = read(fixture, set_id)
    assert result["status"] == "partial_ready"
    assert result["verified_count"] == 2
    assert result["published_count"] == 0
    assert all(item["assessment"] is None for item in result["items"])

    def publish_partial():
        sets.change_set(
            fixture["learner"],
            fixture["study"].study_session_id,
            set_id,
            "publish-partial",
            result["set_version"],
            "partial",
            dsn=fixture["dsn"],
        )

    publish_partial()
    ready = read(fixture, set_id)
    assert ready["published_count"] == 2
    assert ready["requested_count"] == 3
    assert sum(item["state"] == "omitted" for item in ready["items"]) == 1
    assert (
        read_answer_events(
            fixture["learner"],
            fixture["study"].study_session_id,
            dsn=fixture["dsn"],
        )
        == ()
    )
    publish_partial()
    assert read(fixture, set_id) == ready
    assert sets.claim_set_work(dsn=fixture["dsn"]) is None


def test_expired_lease_and_late_result_do_not_publish_or_retry_implicitly(closed_loop):
    fixture = concept_fixture(closed_loop, 1)
    set_id = create(fixture)
    work = sets.claim_set_work(dsn=fixture["dsn"])
    with database_session(fixture["dsn"]) as session:
        group = session.get(AssessmentSet, set_id)
        group.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)

    assert sets.claim_set_work(dsn=fixture["dsn"]) is None
    assert read(fixture, set_id)["status"] == "failed"
    calls = []
    sets.execute_set_work(
        work,
        dsn=fixture["dsn"],
        semantic_call=model_for(fixture, calls=calls),
    )
    assert calls == []
    assert read(fixture, set_id)["published_count"] == 0

    result = read(fixture, set_id)
    sets.change_set(
        fixture["learner"],
        fixture["study"].study_session_id,
        set_id,
        "retry",
        result["set_version"],
        "retry",
        dsn=fixture["dsn"],
    )
    finish_set(fixture)
    assert read(fixture, set_id)["status"] == "ready"


def test_api_preserves_scope_private_preparation_and_read_only_resume(
    closed_loop, tmp_path, monkeypatch
):
    fixture = concept_fixture(closed_loop)
    client = TestClient(_app(fixture["dsn"], tmp_path, monkeypatch), base_url=ORIGIN)
    client.cookies.set("studydy_session", fixture["token"])
    study_session_id = fixture["study"].study_session_id
    base = f"/v1/study-sessions/{study_session_id}/assessment-sets"
    create_body = {
        "schema": "assessment-set-create/v1",
        "target_concept_id": fixture["concept"]["concept_id"],
    }

    created = client.post(
        base,
        headers={**HEADERS, "Idempotency-Key": "http-round"},
        json=create_body,
    )
    assert created.status_code == 202, created.json()
    set_id = created.json()["set_id"]
    assert created.json()["requested_count"] == 3

    work = sets.claim_set_work(dsn=fixture["dsn"])
    calls = []
    sets.execute_set_work(
        work,
        dsn=fixture["dsn"],
        semantic_call=model_for(fixture, calls=calls),
    )
    with database_session(fixture["dsn"]) as session:
        item = session.get(AssessmentSetItem, (work.set_id, work.ordinal))
        hidden_revision = item.prepared_document["public"]["assessment_revision"]
    result = client.get(f"{base}/{set_id}")
    assert result.status_code == 200
    assert result.json()["verified_count"] == 1
    assert all(item["assessment"] is None for item in result.json()["items"])
    assert (
        client.get(
            f"/v1/study-sessions/{study_session_id}/assessments/{hidden_revision}"
        ).status_code
        == 404
    )

    resume_route = (
        f"/v1/materials/{fixture['source'].material_id}"
        f"/knowledge-structures/{fixture['document']['revision']}"
        f"/study-sessions/{study_session_id}/workspace"
    )
    restored = client.get(
        resume_route,
        params={"run_id": str(fixture["run"].run_id), "set_id": set_id},
    )
    assert restored.status_code == 200, restored.json()
    assert restored.json()["schema"] == "study-workspace/v2"
    assert restored.json()["selected_set_id"] == set_id
    assert restored.json()["selected_set"] == result.json()
    assert all(
        item["assessment"] is None for item in restored.json()["selected_set"]["items"]
    )
    assert "assessments" not in restored.json()
    assert len(calls) == 2

    fixed_count = client.post(
        base,
        headers={**HEADERS, "Idempotency-Key": "fixed-count"},
        json={**create_body, "requested_count": 5},
    )
    assert fixed_count.status_code == 400

    finish_set(fixture)
    ready = client.get(f"{base}/{set_id}").json()
    assert ready["published_count"] == 3
    assert (
        not {"runtime_lock_document", "target_plan", "action_receipts"} & ready.keys()
    )
    for item in ready["items"]:
        assert (
            not {"prepared_document", "correct_option_id", "generation_provenance"}
            & item.keys()
        )
    with pytest.raises(assessment_state.AssessmentSetError, match="NOT_FOUND"):
        assessment_state.read_set(
            TrustedLearner(uuid4()),
            study_session_id,
            work.set_id,
            dsn=fixture["dsn"],
        )


def test_ended_study_automatically_cancels_pending_generation(closed_loop):
    fixture = concept_fixture(closed_loop, 1)
    set_id = create(fixture)
    with database_session(fixture["dsn"]) as session:
        study = session.get(StudySession, fixture["study"].study_session_id)
        study.status = "completed"
        study.completed_at = sets._now()

    assert sets.claim_set_work(dsn=fixture["dsn"]) is None
    result = read(fixture, set_id)
    assert result["status"] == "cancelled"
    assert result["published_count"] == 0
    assert (
        read_answer_events(
            fixture["learner"],
            fixture["study"].study_session_id,
            dsn=fixture["dsn"],
        )
        == ()
    )


def test_material_delete_cancels_set_and_late_model_result_cannot_recreate_records(
    closed_loop,
):
    fixture = concept_fixture(closed_loop, 1)
    set_id = create(fixture)
    work = sets.claim_set_work(dsn=fixture["dsn"])
    model = model_for(fixture)

    def discard(client, **kwargs):
        response = model(client, **kwargs)
        assert (
            request_material_discard(
                fixture["learner"].learner_id,
                fixture["source"].material_id,
                dsn=fixture["dsn"],
            )
            == "removed"
        )
        return response

    sets.execute_set_work(work, dsn=fixture["dsn"], semantic_call=discard)
    with database_session(fixture["dsn"]) as session:
        assert session.get(AssessmentSet, set_id) is None
        assert session.get(StudySession, fixture["study"].study_session_id) is None
    assert sets.claim_set_work(dsn=fixture["dsn"]) is None


@pytest.mark.parametrize("committed", [False, True])
def test_uncertain_commit_reuses_verified_result_without_another_model_call(
    closed_loop, monkeypatch, committed
):
    fixture = concept_fixture(closed_loop, 1)
    set_id = create(fixture)
    work = sets.claim_set_work(dsn=fixture["dsn"])
    commit = sets._commit_prepared
    attempt_count = 0

    def uncertain(*args, **kwargs):
        nonlocal attempt_count
        attempt_count += 1
        if attempt_count == 1:
            # 同一個回應中斷分別發生在交易落盤前與落盤後，接手端都必須沿用已驗證的結果。
            if committed:
                commit(*args, **kwargs)
            raise RuntimeError("Synthetic commit response interruption")
        return commit(*args, **kwargs)

    monkeypatch.setattr(sets, "_commit_prepared", uncertain)
    calls = []
    sets.execute_set_work(
        work,
        dsn=fixture["dsn"],
        semantic_call=model_for(fixture, calls=calls),
    )
    result = read(fixture, set_id)
    assert result["status"] == "ready"
    assert result["published_count"] == 1
    assert calls == ["assessment", "assessment_check"]
    assert result["items"][0]["attempts"] == 1
    with database_session(fixture["dsn"]) as session:
        assessments = list(
            session.scalars(
                select(Assessment).where(
                    Assessment.study_session_id == fixture["study"].study_session_id,
                )
            )
        )
        assert len(assessments) == 1


def test_concurrent_creation_replays_same_intent_and_rejects_another_active_set_for_same_concept(
    closed_loop,
):
    fixture = concept_fixture(closed_loop, 1)
    barrier = Barrier(2)

    def concurrent():
        barrier.wait(timeout=5)
        return create(fixture)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = list(pool.map(lambda _: concurrent(), range(2)))
    assert first == second
    with pytest.raises(assessment_state.AssessmentSetError, match="ACTIVE"):
        create(fixture, "another-intent")
    with database_session(fixture["dsn"]) as session:
        groups = list(
            session.scalars(
                select(AssessmentSet).where(
                    AssessmentSet.study_session_id == fixture["study"].study_session_id,
                )
            )
        )
        assert len(groups) == 1


def test_retry_only_failed_point_and_published_scope_is_immutable(closed_loop):
    fixture = concept_fixture(closed_loop)
    set_id = create(fixture)
    finish_set(fixture, fail={1})
    with database_session(fixture["dsn"]) as session:
        preserved = {
            item.ordinal: deepcopy(item.prepared_document)
            for item in session.scalars(
                select(AssessmentSetItem).where(
                    AssessmentSetItem.set_id == set_id,
                )
            )
            if item.state == "verified"
        }

    before = read(fixture, set_id)
    sets.change_set(
        fixture["learner"],
        fixture["study"].study_session_id,
        set_id,
        "retry",
        before["set_version"],
        "retry-failed",
        dsn=fixture["dsn"],
    )
    calls = []
    finish_set(fixture, calls=calls)
    ready = read(fixture, set_id)
    assert calls == ["assessment", "assessment_check"]
    assert ready["published_count"] == 3
    for item in ready["items"]:
        if item["ordinal"] in preserved:
            assert item["assessment"] == preserved[item["ordinal"]]["public"]
            assert item["attempts"] == 1
        else:
            assert item["attempts"] == 2

    assert ready["requested_count"] == before["requested_count"]


def test_heading_classification_does_not_exclude_a_grounded_definition(closed_loop):
    fixture = concept_fixture(
        closed_loop,
        1,
        facts=["The integer at position i is stored in list[i]."],
        evidence_kind="heading",
    )
    assert all(row["kind"] == "heading" for row in fixture["document"]["evidence"])
    result = read(fixture, create(fixture))
    assert result["requested_count"] == 1
    assert (
        result["items"][0]["target_claim_id"]
        == fixture["concept"]["claims"][0]["claim_id"]
    )


def test_heartbeat_retries_storage_failure_but_stops_on_stale_work(monkeypatch):
    group = SimpleNamespace(lease_expires_at=None)
    calls = []

    class Stop:
        def wait(self, _):
            return len(calls) >= 3

    def leased(*_):
        calls.append(True)
        if len(calls) == 1:
            raise RuntimeError("synthetic storage failure")
        if len(calls) == 3:
            raise assessment_state.AssessmentSetError("ASSESSMENT_SET_STALE_WORK")
        return None, None, None, group

    monkeypatch.setattr(sets, "database_session", lambda _: nullcontext(None))
    monkeypatch.setattr(sets, "_leased", leased)
    sets._heartbeat(None, Stop(), None)
    assert len(calls) == 3
    assert group.lease_expires_at is not None


@pytest.mark.parametrize("intent", ["discard", "shutdown", "lost-token"])
def test_blocking_semantic_wait_exits_without_publishing(
    closed_loop, monkeypatch, intent
):
    from threading import Event, Thread
    from runtime.infra.semantic_service import request_semantics
    from backend.tests.inference_test_support import blocked_http

    fixture = concept_fixture(closed_loop, 1)
    set_id = create(fixture)
    work = sets.claim_set_work(dsn=fixture["dsn"])
    shutdown = Event()
    monkeypatch.setattr(sets, "_LEASE_HEARTBEAT_SECONDS", 0.05)
    finished = Event()

    def execute():
        try:
            sets.execute_set_work(
                work,
                dsn=fixture["dsn"],
                semantic_call=request_semantics,
                shutdown=shutdown,
            )
        finally:
            finished.set()

    with blocked_http(monkeypatch) as server:
        thread = Thread(target=execute, daemon=True)
        thread.start()
        try:
            assert server.entered.wait(5)
            # 確定模型請求正在等待才中斷，測到的是工作進行中的取消。
            if intent == "discard":
                request_material_discard(
                    fixture["learner"].learner_id,
                    fixture["source"].material_id,
                    dsn=fixture["dsn"],
                )
            elif intent == "shutdown":
                shutdown.set()
            else:
                with database_session(fixture["dsn"]) as session:
                    # 只更換租約身分，重現目前工作失去寫入權、資料列仍存在的狀態。
                    session.get(AssessmentSet, set_id).lease_token = uuid4()
            assert finished.wait(3)
            thread.join(1)
            assert not thread.is_alive()
            with database_session(fixture["dsn"]) as session:
                assert (
                    session.scalar(
                        select(Assessment).where(
                            Assessment.study_session_id == work.study_session_id
                        )
                    )
                    is None
                )
                group = session.get(AssessmentSet, set_id)
                if intent == "discard":
                    assert group is None
                else:
                    assert group.status == "preparing"
                    assert (
                        session.get(
                            AssessmentSetItem, (set_id, work.ordinal)
                        ).prepared_document
                        is None
                    )
            server.release.set()
        finally:
            server.release.set()
            thread.join(3)


def test_worker_shutdown_interrupts_assessment_and_does_not_claim_again(
    closed_loop, monkeypatch
):
    import runtime.workers as workers
    from backend.tests.inference_test_support import blocked_http

    fixture = concept_fixture(closed_loop, 1)
    set_id = create(fixture)
    claimed = []
    claim = sets.claim_set_work

    def observe(**kwargs):
        work = claim(**kwargs)
        claimed.append(work)
        return work

    monkeypatch.setattr(sets, "claim_set_work", observe)
    monkeypatch.setattr(workers, "_SHUTDOWN_WAIT_SECONDS", 2)
    with blocked_http(monkeypatch) as server:
        worker = workers.RuntimeWorkers(fixture["dsn"], closed_loop[2])
        worker.start()
        try:
            assert server.entered.wait(5)
            worker.stop()
            worker.stop()
            assert not worker._thread.is_alive()
            assert not worker._assessment_thread.is_alive()
            assert not worker._maintenance_thread.is_alive()
            assert len(claimed) == 1
            with database_session(fixture["dsn"]) as session:
                group = session.get(AssessmentSet, set_id)
                assert group.status == "preparing"
                assert (
                    session.get(
                        AssessmentSetItem, (set_id, claimed[0].ordinal)
                    ).prepared_document
                    is None
                )
        finally:
            server.release.set()
            worker.stop()
