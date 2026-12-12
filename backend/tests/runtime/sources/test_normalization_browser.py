"""真 API／DB／converter；不啟動語意 worker，任何模型 HTTP 都拒絕。

對象：來源上傳介面 → runtime.sources.source_normalization → 轉檔結果與來源回查。
"""

from threading import Event, Thread

import httpx

import runtime.api.app as api
from backend.tests.browser_e2e_runner import PORT, local_api, main as run_browser
from runtime.sources.source_normalization import normalize_next
from backend.tests.product_fixtures import closed_loop

import pytest


pytestmark = pytest.mark.integration


def test_real_normalization_browser(closed_loop, monkeypatch):
    settings = closed_loop[2]
    dsn = closed_loop[4]
    attempts = []
    errors = []

    def reject(*args, **kwargs):
        attempts.append("unexpected-model-http")
        raise AssertionError("MODEL_NOT_ALLOWED")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reject)
    monkeypatch.setenv("STUDYDY_E2E_NORMALIZATION_REAL", "true")
    app = api.create_app(
        api.ApiSettings(
            profile="local",
            public_origin=f"http://127.0.0.1:{PORT}",
            secure_cookie=False,
            local_config=settings,
            dsn=dsn,
        )
    )
    stop = Event()

    def convert_only():
        while not stop.is_set():
            try:
                normalize_next(dsn=dsn)
            except Exception as error:
                errors.append(type(error).__name__)
                return
            stop.wait(0.1)

    thread = Thread(target=convert_only)
    thread.start()
    try:
        with local_api(app):
            assert run_browser("e2e/api/material-flow/normalization.spec.ts") == 0
    finally:
        stop.set()
        thread.join(timeout=65)

    assert not thread.is_alive()
    assert errors == []
    assert attempts == []
