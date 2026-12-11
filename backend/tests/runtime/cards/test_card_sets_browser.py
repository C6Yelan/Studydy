"""透過隔離真 API／DB 驗證保存卡組、重新登入與來源回查。

對象：卡組介面 → runtime.cards.card_sets API → 卡組與來源記錄。
"""

import httpx
import psycopg
from threading import Event, Thread

from runtime.cards import card_generation
from backend.tests.browser_e2e_runner import browser_app, local_api, main as run_browser
from backend.tests.product_fixtures import closed_loop
from backend.tests.cards_test_support import response

import pytest


pytestmark = pytest.mark.integration


def test_card_sets_browser(closed_loop, monkeypatch):
    _, _, settings, _, dsn, _ = closed_loop
    monkeypatch.setenv("STUDYDY_E2E_CARDS", "true")

    def reject(*args, **kwargs):
        raise AssertionError("MODEL_NOT_ALLOWED")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reject)
    app = browser_app(settings, dsn)
    stop = Event()
    failures = []

    def generate():
        try:
            while not stop.wait(0.05):
                card_generation.step(dsn=dsn, call=response)
        except Exception as error:
            failures.append(error)

    worker = Thread(target=generate, daemon=True)
    worker.start()
    try:
        with local_api(app):
            assert run_browser("e2e/api/concept-cards/concept-cards.spec.ts") == 0
    finally:
        stop.set()
        worker.join(timeout=10)
    assert not worker.is_alive()
    assert failures == []
    with psycopg.connect(dsn) as connection:
        assert connection.execute("SELECT count(*) FROM study_sessions").fetchone() == (
            0,
        )
        assert connection.execute("SELECT count(*) FROM answer_events").fetchone() == (
            0,
        )
        assert connection.execute("SELECT count(*) FROM materials").fetchone() == (1,)
