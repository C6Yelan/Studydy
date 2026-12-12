"""使用受控回應驗證跨版本檢測承接，保留原始成績與來源。

對象：learning_adaptation 的檢測承接與 learner_progress。
環境：需隔離 PostgreSQL。
"""

from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from backend.tests.assessment_fixtures import (
    concept_fixture,
    create,
    finish,
    answer,
    read,
    supplement,
    change,
)
from backend.tests.passed_check_test_support import append_revision, passed_fixture
from backend.tests.product_fixtures import closed_loop, ORIGIN, _app
from learning_adaptation import assessment_sets as sets
from learning_adaptation.learner_progress import derive_learner_progress, apply_guidance


pytestmark = pytest.mark.integration


def test_complete_check_and_followup_carry_to_appended_revision_and_keep_history(
    closed_loop, monkeypatch, tmp_path
):
    old, root = passed_fixture(closed_loop, count=5, remediation=True)
    original_result = read(old, root)
    original_structure = deepcopy(old["document"])
    new = append_revision(old)
    progress = derive_learner_progress(
        new["learner"], new["study"].study_session_id, dsn=new["dsn"]
    )
    state = next(
        s
        for s in progress.concept_states
        if s.concept_id == new["concept"]["concept_id"]
    )
    (cycle,) = progress.assessment_cycles
    assert (
        cycle["concept_id"]
        == new["concept"]["concept_id"]
        != old["concept"]["concept_id"]
    )
    assert cycle["outcome"] == "passed" and cycle["passed_count"] == 5
    assert cycle["remediation_passed_count"] == 1
    assert cycle["inherited_from"] == {
        "study_session_id": str(old["study"].study_session_id),
        "knowledge_structure_revision": old["document"]["revision"],
        "run_id": old["document"]["run_id"],
    }
    assert state.attempts == 7 and state.correct_answers == 6
    assert state.status == "completed" and len(state.completed_claim_ids) == 5
    assert progress.next_action.action == "advance"
    assert progress.next_action.target_concept_id != new["concept"]["concept_id"]
    client = TestClient(_app(new["dsn"], tmp_path, monkeypatch), base_url=ORIGIN)
    client.cookies.set("studydy_session", new["token"])
    path = (
        f"/v1/materials/{new['source'].material_id}/knowledge-structures/{new['document']['revision']}"
        f"/study-sessions/{new['study'].study_session_id}/workspace"
    )
    response = client.get(path, params={"run_id": new["document"]["run_id"]})
    assert response.status_code == 200, response.json()
    assert response.json()["assessment_sets"] == []
    assert (
        response.json()["progress"]["assessment_cycles"][0]["inherited_from"]
        == cycle["inherited_from"]
    )
    assert response.json()["selected_set_id"] is None
    advanced = apply_guidance(
        new["learner"],
        new["study"].study_session_id,
        progress.guidance_revision,
        dsn=new["dsn"],
    )
    assert advanced.current_concept_id == progress.next_action.target_concept_id
    assert read(old, root) == original_result
    assert old["document"] == original_structure


@pytest.mark.parametrize("mutation", ["added_point", "changed_text", "ambiguous"])
def test_changed_or_ambiguous_concept_does_not_inherit_a_whole_check(
    closed_loop, mutation
):
    old, _ = passed_fixture(closed_loop)
    new = append_revision(old, mutation=mutation)
    progress = derive_learner_progress(
        new["learner"], new["study"].study_session_id, dsn=new["dsn"]
    )
    assert progress.assessment_cycles == []
    assert progress.next_action.action == "assess"


def test_current_revision_check_supersedes_inherited_pass(closed_loop):
    old, _ = passed_fixture(closed_loop)
    new = append_revision(old)
    root = create(new, "new-check")
    progress = derive_learner_progress(
        new["learner"], new["study"].study_session_id, dsn=new["dsn"]
    )
    (cycle,) = progress.assessment_cycles
    assert cycle["diagnostic_set_id"] == str(root) and cycle["outcome"] == "in_progress"
    assert not cycle.get("inherited_from")
    assert progress.next_action.action == "continue_set"
    finish(new, "new-version-check")
    answer(new, root, wrong={1})
    progress = derive_learner_progress(
        new["learner"], new["study"].study_session_id, dsn=new["dsn"]
    )
    assert progress.assessment_cycles[0]["outcome"] == "needs_review"
    assert progress.next_action.action == "advance"
    assert (
        next(
            s
            for s in progress.concept_states
            if s.concept_id == new["concept"]["concept_id"]
        ).status
        == "completed"
    )


def test_partial_check_completion_carries_after_append(closed_loop):
    old = concept_fixture(closed_loop, 3)
    root = create(old)
    finish(old, fail={2})
    change(old, root, "publish-partial")
    answer(old, root)
    assert read(old, root)["cycle"]["outcome"] == "passed"
    new = append_revision(old)
    progress = derive_learner_progress(
        new["learner"], new["study"].study_session_id, dsn=new["dsn"]
    )
    assert progress.assessment_cycles[0]["outcome"] == "passed"
    assert (
        next(
            s
            for s in progress.concept_states
            if s.concept_id == new["concept"]["concept_id"]
        ).attempts
        == 2
    )


def test_newer_practice_does_not_revoke_historical_completion(closed_loop):
    old, _ = passed_fixture(closed_loop)
    middle = append_revision(old)
    create(middle, "unfinished-new-check")
    current = append_revision(middle)
    progress = derive_learner_progress(
        current["learner"], current["study"].study_session_id, dsn=current["dsn"]
    )
    assert progress.assessment_cycles[0]["outcome"] == "passed"


def test_wrong_history_cannot_be_bypassed_by_new_revision_first_correct(closed_loop):
    old = concept_fixture(closed_loop, 1)
    root = create(old)
    finish(old)
    answer(old, root, wrong={1})
    new = append_revision(old)
    root = create(new, "new-check")
    finish(new, "new-diagnostic")
    answer(new, root)
    assert read(new, root)["cycle"]["outcome"] == "needs_review"
    progress = derive_learner_progress(
        new["learner"], new["study"].study_session_id, dsn=new["dsn"]
    )
    assert progress.next_action.action == "remediate"
    child = supplement(new, root)
    finish(new, "second-distinct-correct")
    answer(new, child)
    assert read(new, root)["cycle"]["outcome"] == "passed"
