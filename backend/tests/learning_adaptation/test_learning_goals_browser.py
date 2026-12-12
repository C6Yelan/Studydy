"""真 UI 設目標、選程度、作答，再讀目標進度；模型只用受控替身。

對象：學習目標頁 → API → learning_adaptation.learning_goals 與題組作答。
環境：需隔離 PostgreSQL 與瀏覽器。
"""

from datetime import timedelta
import json
from threading import Event

from sqlalchemy import select

from backend.tests.assessment_fixtures import concept_fixture, model_for
from backend.tests.assessment_browser_support import (
    assessment_browser_app,
    assessment_browser_worker,
)
from backend.tests.browser_test_support import block_model_http
from backend.tests.product_fixtures import closed_loop
from backend.tests.browser_e2e_runner import local_api, main as run_browser
from learning_adaptation import learning_goals
from runtime.storage.database import database_session
from runtime.storage.tables import AnswerEvent, LearningGoal, StudySession

import pytest


pytestmark = pytest.mark.integration


def test_goal_browser_saves_and_counts_real_answers_without_completing_material(
    closed_loop, monkeypatch
):
    fixture = concept_fixture(closed_loop, 2)
    app = assessment_browser_app(fixture, monkeypatch)
    model = model_for(fixture)
    block_model_http(monkeypatch)
    target_date = learning_goals._now().astimezone(
        learning_goals.TIMEZONE
    ).date() + timedelta(days=3)
    monkeypatch.setenv("STUDYDY_E2E_LEARNING_GOALS", "true")
    monkeypatch.setenv(
        "STUDYDY_E2E_GOAL_DATA",
        json.dumps(
            {
                "material": str(fixture["source"].material_id),
                "run": str(fixture["run"].run_id),
                "revision": fixture["document"]["revision"],
                "session": str(fixture["study"].study_session_id),
                "concept": fixture["concept"]["concept_id"],
                "target_date": target_date.isoformat(),
            }
        ),
    )
    with (
        assessment_browser_worker(fixture["dsn"], lambda _: model, Event()),
        local_api(app),
    ):
        assert run_browser("e2e/api/learning-goals/learning-goals.spec.ts") == 0
    with database_session(fixture["dsn"]) as db:
        goal = db.get(LearningGoal, fixture["source"].material_id)
        assert goal.target_date == target_date and goal.target_percent == 60
        events = db.scalars(
            select(AnswerEvent).where(
                AnswerEvent.study_session_id == fixture["study"].study_session_id
            )
        ).all()
        assert len(events) == 2 and all(event.is_correct for event in events)
        assert (
            db.get(StudySession, fixture["study"].study_session_id).status == "active"
        )
        view = learning_goals.read_goal(
            db, fixture["learner"].learner_id, fixture["source"].material_id
        )
        assert view["goal"]["achieved"] and view["goal"]["completed_points"] == 2
