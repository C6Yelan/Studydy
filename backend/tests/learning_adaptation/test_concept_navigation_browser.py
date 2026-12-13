"""A 出題中仍能進入 B；每個觀念的原題組與作答獨立保存。

對象：題組頁切換概念時，API 與 learning_adaptation.assessment_sets 的背景生成及狀態讀回。
環境：需隔離 PostgreSQL 與瀏覽器，出題回應受控。
"""

import json
from threading import Event

import httpx
from sqlalchemy import select

from backend.tests.assessment_browser_support import (
    assessment_browser_app,
    assessment_browser_worker,
)
from backend.tests.browser_e2e_runner import local_api, main as run_browser
from runtime.storage.tables import AssessmentSet, AnswerEvent
from runtime.storage.database import database_session
from backend.tests.assessment_fixtures import (
    other_concept,
    other_model,
    concept_fixture,
    model_for,
)
from backend.tests.product_fixtures import closed_loop

import pytest


pytestmark = pytest.mark.integration


# 題組隔離與衝突接續使用真 API；各版面導覽由 mock 驗證。
def test_navigation_keeps_unfinished_concepts_and_resumes_duplicate_intent(
    closed_loop, monkeypatch
):
    fixture = concept_fixture(closed_loop, 1)
    other = other_concept(fixture)
    app = assessment_browser_app(fixture, monkeypatch)
    release = Event()
    stop = Event()
    base_model = model_for(fixture)

    def model(client, **kwargs):
        # 先保持 A 的出題未完成，讓瀏覽器實際切換到 B 後再放行。
        while not release.wait(0.05):
            if stop.is_set():
                raise RuntimeError("Fixture stopped")
        claim = kwargs["request"]["claim"]
        value = claim["text"] if isinstance(claim, dict) else claim
        if value == "Other topic uses EXTERNAL.":
            return other_model(client, **kwargs)
        return base_model(client, **kwargs)

    @app.post("/v1/__test/navigation/release")
    def release_generation():
        release.set()
        return {"released": True}

    def no_http(*args, **kwargs):
        raise AssertionError("NO_MODEL_HTTP")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_http)
    monkeypatch.setenv("STUDYDY_E2E_CONCEPT_NAVIGATION", "true")
    monkeypatch.setenv(
        "STUDYDY_E2E_NAVIGATION_DATA",
        json.dumps(
            {
                "material": str(fixture["source"].material_id),
                "run": str(fixture["run"].run_id),
                "revision": fixture["document"]["revision"],
                "session": str(fixture["study"].study_session_id),
                "second": other["concept_id"],
            }
        ),
    )
    with (
        assessment_browser_worker(
            fixture["dsn"], lambda _: model, stop, release=release
        ),
        local_api(app),
    ):
        assert run_browser("e2e/api/knowledge-map/concept-navigation.spec.ts") == 0

    with database_session(fixture["dsn"]) as session:
        groups = list(
            session.scalars(
                select(AssessmentSet).where(
                    AssessmentSet.study_session_id == fixture["study"].study_session_id,
                )
            )
        )
        assert len(groups) == 2
        assert (
            next(
                group
                for group in groups
                if group.target_concept_id == fixture["concept"]["concept_id"]
            ).status
            == "ready"
        )
        assert (
            next(
                group
                for group in groups
                if group.target_concept_id == other["concept_id"]
            ).status
            == "completed"
        )
        answers = list(
            session.scalars(
                select(AnswerEvent).where(
                    AnswerEvent.study_session_id == fixture["study"].study_session_id,
                )
            )
        )
        assert len(answers) == 1
