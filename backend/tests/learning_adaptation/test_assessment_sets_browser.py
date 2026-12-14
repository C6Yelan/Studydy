"""單一觀念題組的真 API／DB browser：受控模型，沒有外部模型請求。

對象：題組頁透過 API 走 learning_adaptation.assessment_sets 的出題、作答與交卷。
"""

import json
from threading import Event
from uuid import UUID

import pytest
from sqlalchemy import select

from backend.tests.assessment_browser_support import (
    assessment_browser_app,
    assessment_browser_worker,
)
from backend.tests.browser_test_support import block_model_http
from runtime.storage.tables import AssessmentSet, AnswerEvent
from runtime.storage.database import database_session
from backend.tests.browser_e2e_runner import local_api, main as run_browser
from backend.tests.product_fixtures import closed_loop
from backend.tests.assessment_fixtures import concept_fixture, model_for


pytestmark = pytest.mark.integration


# 分別驗證 409 同步後的交卷回應遺失、直接交卷回應遺失；版面由 study-* mock 驗證。
@pytest.mark.parametrize("scenario", ["version-conflict", "response-lost"])
def test_whole_set_browser_submits_once_and_restores_all_answers(
    closed_loop, monkeypatch, scenario
):
    fixture = concept_fixture(closed_loop, 3)
    app = assessment_browser_app(fixture, monkeypatch)

    release = Event()
    stop = Event()
    base_model = model_for(fixture)

    def model(*args, **kwargs):
        # 先讓瀏覽器確認準備中與重整畫面，再允許模型完成。
        while not release.wait(0.05):
            if stop.is_set():
                raise RuntimeError("Fixture stopped")
        return base_model(*args, **kwargs)

    @app.post("/v1/__test/sets/{set_id}/version")
    def advance_version(set_id: UUID):
        # 模擬讀取後的並行狀態更新，驗證交卷遇到明確 409 後不重用舊版本。
        with database_session(fixture["dsn"]) as session:
            group = session.get(AssessmentSet, set_id)
            assert group.study_session_id == fixture["study"].study_session_id
            group.set_version += 1
        return {"updated": True}

    @app.post("/v1/__test/sets/release")
    def release_generation():
        release.set()
        return {"released": True}

    block_model_http(monkeypatch)
    monkeypatch.setenv("STUDYDY_E2E_ASSESSMENT_SET", "true")
    monkeypatch.setenv(
        "STUDYDY_E2E_SET_DATA",
        json.dumps(
            {
                "material": str(fixture["source"].material_id),
                "run": str(fixture["run"].run_id),
                "revision": fixture["document"]["revision"],
                "session": str(fixture["study"].study_session_id),
                "concept": fixture["concept"]["concept_id"],
                "scenario": scenario,
            }
        ),
    )

    with (
        assessment_browser_worker(
            fixture["dsn"], lambda _: model, stop, release=release
        ),
        local_api(app),
    ):
        assert run_browser("e2e/api/assessment/assessment-sets.spec.ts") == 0

    with database_session(fixture["dsn"]) as session:
        groups = list(
            session.scalars(
                select(AssessmentSet).where(
                    AssessmentSet.study_session_id == fixture["study"].study_session_id,
                )
            )
        )
        answers = list(
            session.scalars(
                select(AnswerEvent).where(
                    AnswerEvent.study_session_id == fixture["study"].study_session_id,
                )
            )
        )
        assert len(groups) == 1
        assert groups[0].status == "completed"
        assert len(answers) == 3
        assert sum(answer.is_correct for answer in answers) == 2
