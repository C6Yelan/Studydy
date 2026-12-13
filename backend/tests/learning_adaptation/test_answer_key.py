"""驗證 learning_adaptation.assessment_sets 回傳的交卷回饋。

測試情境：
- 交卷後從已保存的題組讀回正解。
環境：需隔離 PostgreSQL。
"""

from copy import deepcopy

from fastapi.testclient import TestClient

from backend.tests.assessment_fixtures import (
    concept_fixture,
    create,
    finish_set,
    read,
    answers_for,
)
from backend.tests.product_fixtures import (
    closed_loop,
    HEADERS,
    ORIGIN,
    _app,
    product_snapshot,
)

import pytest


pytestmark = pytest.mark.integration


def test_submitted_feedback_exposes_saved_answer_key_without_changing_public_question(
    closed_loop, tmp_path, monkeypatch
):
    fixture = concept_fixture(closed_loop, 2)
    set_id = create(fixture)
    finish_set(fixture)
    group = read(fixture, set_id)
    answers = answers_for(fixture, set_id)
    correct = {
        answer["assessment_revision"]: answer["selected_option_id"]
        for answer in answers
    }
    original_questions = [deepcopy(item["assessment"]) for item in group["items"]]
    answers[0]["selected_option_id"] = next(
        option["option_id"]
        for option in original_questions[0]["options"]
        if option["option_id"] != correct[answers[0]["assessment_revision"]]
    )
    client = TestClient(_app(fixture["dsn"], tmp_path, monkeypatch), base_url=ORIGIN)
    client.cookies.set("studydy_session", fixture["token"])
    url = f"/v1/study-sessions/{fixture['study'].study_session_id}/assessment-sets/{set_id}"
    response = client.post(
        url + "/submissions",
        headers={**HEADERS, "Idempotency-Key": "answer-key-submit"},
        json={
            "schema": "assessment-set-submission/v1",
            "expected_set_version": group["set_version"],
            "answers": answers,
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "completed"
    assert [item["assessment"] for item in result["items"]] == original_questions
    for item in result["items"]:
        feedback = item["feedback"]
        assert feedback["schema"] == "answer-feedback/v1"
        assert feedback["correct_option_id"] == correct[feedback["assessment_revision"]]
        assert (
            "correct_option_id" not in item["assessment"]
            and "rationale" not in item["assessment"]
        )
    assert (
        result["items"][0]["feedback"]["selected_option_id"]
        != result["items"][0]["feedback"]["correct_option_id"]
    )

    before = product_snapshot(fixture["dsn"])
    restored = client.get(url)
    assert restored.status_code == 200, restored.text
    assert restored.json()["status"] == "completed"
    assert [
        item["assessment"] for item in restored.json()["items"]
    ] == original_questions
    assert {
        item["feedback"]["assessment_revision"]: item["feedback"]["correct_option_id"]
        for item in restored.json()["items"]
    } == correct
    assert product_snapshot(fixture["dsn"]) == before
