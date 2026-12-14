"""錯題補強的真 API／DB 瀏覽器，模型全數由受控 fixture 提供。

對象：題組補強頁與 learning_adaptation.assessment_sets 的建立、交卷與結果回讀。建立回應遺失時，從既有補強輪次接續。
"""

from copy import deepcopy
import json
from threading import Event

from sqlalchemy import select

from backend.tests.assessment_browser_support import (
    assessment_browser_app,
    assessment_browser_worker,
)
from backend.tests.browser_test_support import block_model_http
from runtime.storage.tables import AssessmentSet, AssessmentSetItem, AnswerEvent
from runtime.storage.database import database_session
from backend.tests.browser_e2e_runner import local_api, main as run_browser
from backend.tests.product_fixtures import closed_loop
from backend.tests.assessment_fixtures import concept_fixture, model_for, other_model

import pytest


pytestmark = pytest.mark.integration


# API／DB 流程與 study-* mock 的版面測試分開執行。
def test_direct_remediation_resumes_after_lost_create_response_without_duplicates(
    closed_loop, monkeypatch
):
    fixture = concept_fixture(closed_loop, 3)
    app = assessment_browser_app(fixture, monkeypatch)

    stop = Event()
    calls = []
    round_by_set = {}
    original_prompt_by_generated_prompt = {}
    base_model = model_for(fixture, calls=calls)

    def model_for_work(work):
        if work.set_id not in round_by_set:
            round_by_set[work.set_id] = len(round_by_set) + 1

        def model(client, **kwargs):
            request = kwargs["request"]
            # 「繼續下一個概念」直接建立 Other topic 的題組。
            if (
                request["claim"]["text"].startswith("Other topic")
                if kwargs["task"] == "assessment"
                else "other topic" in request["questions"][0]["prompt"]
            ):
                calls.append(kwargs["task"])
                return other_model(client, **kwargs)
            if kwargs["task"] == "assessment":
                response = base_model(client, **kwargs)
                for candidate in response["candidates"]:
                    original_prompt = candidate["prompt"]
                    # 補強題需要不同題幹，避免與前一輪形成完全相同的題目。
                    candidate["prompt"] = (
                        f"Round {round_by_set[work.set_id]}: {original_prompt}"
                    )
                    original_prompt_by_generated_prompt[candidate["prompt"]] = (
                        original_prompt
                    )
                return response
            request = deepcopy(kwargs["request"])
            for question in request["questions"]:
                question["prompt"] = original_prompt_by_generated_prompt[
                    question["prompt"]
                ]
            return base_model(client, **{**kwargs, "request": request})

        return model

    block_model_http(monkeypatch)
    monkeypatch.setenv("STUDYDY_E2E_REMEDIATION", "true")
    monkeypatch.setenv(
        "STUDYDY_E2E_REMEDIATION_DATA",
        json.dumps(
            {
                "material": str(fixture["source"].material_id),
                "run": str(fixture["run"].run_id),
                "revision": fixture["document"]["revision"],
                "session": str(fixture["study"].study_session_id),
                "concept": fixture["concept"]["concept_id"],
            }
        ),
    )

    with (
        assessment_browser_worker(fixture["dsn"], model_for_work, stop) as errors,
        local_api(app),
    ):
        result = run_browser("e2e/api/assessment/assessment-remediation.spec.ts")
        if result:
            with database_session(fixture["dsn"]) as session:
                groups = list(
                    session.scalars(
                        select(AssessmentSet).where(
                            AssessmentSet.study_session_id
                            == fixture["study"].study_session_id,
                        )
                    )
                )
                items = list(
                    session.scalars(
                        select(AssessmentSetItem).where(
                            AssessmentSetItem.study_session_id
                            == fixture["study"].study_session_id,
                        )
                    )
                )
                print(
                    json.dumps(
                        {
                            "worker_errors": errors,
                            "calls": calls,
                            "groups": [group.status for group in groups],
                            "items": [
                                (item.state, item.failure_reason) for item in items
                            ],
                        }
                    )
                )
        assert result == 0

    with database_session(fixture["dsn"]) as session:
        groups = list(
            session.scalars(
                select(AssessmentSet).where(
                    AssessmentSet.study_session_id == fixture["study"].study_session_id,
                )
            )
        )
        following = [
            group
            for group in groups
            if group.target_concept_id != fixture["concept"]["concept_id"]
        ]
        assert [group.status for group in following] == ["ready"]
        groups = [group for group in groups if group not in following]
        assert len(groups) == 4
        assert all(group.status == "completed" for group in groups)
        root = next(group for group in groups if group.kind == "diagnostic")
        assert all(
            group.diagnostic_set_id == root.set_id
            for group in groups
            if group.kind == "remediation"
        )

        answers = list(
            session.scalars(
                select(AnswerEvent).where(
                    AnswerEvent.study_session_id == fixture["study"].study_session_id,
                )
            )
        )
        assert len(answers) == 8
        assert sum(answer.is_correct for answer in answers) == 5
