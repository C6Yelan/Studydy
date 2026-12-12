"""真筆記 API 與隔離 DB 的 UI 保存／來源／按需生成流程。

對象：筆記介面經 API 使用 runtime.notes.material_notes 的生成和讀取流程。
"""

import json
from threading import Event
from sqlalchemy import select
from backend.tests.assessment_fixtures import concept_fixture
from backend.tests.assessment_browser_support import assessment_browser_app
from backend.tests.browser_test_support import block_model_http, browser_worker
from backend.tests.product_fixtures import closed_loop
from backend.tests.browser_e2e_runner import local_api, main as run_browser
from runtime.notes import material_notes as mn
from runtime.storage.database import database_session
from runtime.storage.tables import NoteAnnotation
from backend.tests.note_test_support import answer, drain

import pytest


pytestmark = pytest.mark.integration


def test_notes_browser_persists_annotations_and_generates_full_notes(
    closed_loop, monkeypatch
):
    f = concept_fixture(closed_loop, 2)
    app = assessment_browser_app(f, monkeypatch)
    drain(f)
    stop = Event()
    block_model_http(monkeypatch)

    def step():
        mn.step(dsn=f["dsn"], call=answer, stop=stop)

    monkeypatch.setenv("STUDYDY_E2E_NOTES", "true")
    monkeypatch.setenv(
        "STUDYDY_E2E_NOTES_DATA", json.dumps({"material": str(f["source"].material_id)})
    )
    with browser_worker(step, stop), local_api(app):
        assert run_browser("e2e/api/notes/notes.spec.ts") == 0
    with database_session(f["dsn"]) as db:
        values = db.scalars(
            select(NoteAnnotation).where(
                NoteAnnotation.material_id == f["source"].material_id
            )
        ).all()
        assert sorted(value.body for value in values) == [
            "完整筆記的複習想法",
            "真 API 保存我的複習想法",
        ]
