"""API 啟停失敗仍清理已啟動的背景工作；不連線 DB 或模型。

對象：runtime.api.app 的生命週期與 runtime.workers 的清理責任。
"""

from contextlib import nullcontext

import pytest
from fastapi.testclient import TestClient

import runtime.api.app as api
import runtime.workers as workers


pytestmark = pytest.mark.integration


START_ORDER = (
    "runtime",
    "voice",
    "scene",
    "video",
    "research",
    "card",
    "podcast",
    "chapters",
)
STOP_ORDER = (
    "chapters",
    "podcast",
    "scene",
    "video",
    "research",
    "card",
    "voice",
    "runtime",
)


def application(monkeypatch, *, fail_start=None, fail_stop=None):
    active = set()
    events = []

    class Worker:
        def __init__(self, name):
            self.name = name

        def start(self):
            events.append(("start", self.name))
            if self.name == "runtime":
                # RuntimeWorkers.start 可能已開執行緒，才在恢復或 readiness 階段失敗。
                active.add(self.name)
            if self.name == fail_start:
                raise RuntimeError("synthetic startup failure")
            active.add(self.name)
            return self

        def stop(self):
            events.append(("stop", self.name))
            active.discard(self.name)
            if self.name == fail_stop:
                raise RuntimeError("synthetic shutdown failure")

        def is_alive(self):
            return self.name in active

    monkeypatch.setattr(workers, "RuntimeWorkers", lambda *_: Worker("runtime"))
    monkeypatch.setattr(
        workers,
        "BackgroundWorker",
        lambda *_, error_code, **__: Worker(
            error_code.removesuffix("_WORKER_FAILED").lower()
        ),
    )
    monkeypatch.setattr(api, "runtime_binding", lambda _: {})
    settings = api.ApiSettings(
        profile="local",
        public_origin="http://127.0.0.1:4173",
        secure_cookie=False,
        local_config={},
        dsn=None,
    )
    return api.create_app(settings), active, events


@pytest.mark.parametrize("failed", START_ORDER)
def test_partial_startup_closes_every_started_worker(monkeypatch, failed):
    app, active, events = application(monkeypatch, fail_start=failed)
    with pytest.raises(RuntimeError, match="synthetic startup failure"):
        with TestClient(app):
            pytest.fail("failed startup must not serve requests")
    assert active == set()
    started = set(START_ORDER[: START_ORDER.index(failed)]) | {"runtime"}
    assert [name for action, name in events if action == "stop"] == [
        name for name in STOP_ORDER if name in started
    ]


@pytest.mark.parametrize("failed", [None, *STOP_ORDER], ids=["normal", *STOP_ORDER])
def test_stop_order_is_preserved_even_when_a_worker_fails(monkeypatch, failed):
    app, active, events = application(monkeypatch, fail_stop=failed)
    outcome = (
        nullcontext()
        if failed is None
        else pytest.raises(RuntimeError, match="synthetic shutdown failure")
    )
    with outcome, TestClient(app) as client:
        if failed is None:
            assert active == set(START_ORDER)
            assert client.get("/v1/openapi.json").status_code == 200
    assert active == set()
    assert [name for action, name in events if action == "stop"] == list(STOP_ORDER)
    if failed is None:
        assert events == [
            *(("start", name) for name in START_ORDER),
            *(("stop", name) for name in STOP_ORDER),
        ]


@pytest.mark.parametrize("failed", START_ORDER)
def test_readiness_requires_started_workers_and_database_without_changing_api(
    monkeypatch, failed
):
    app, active, _ = application(monkeypatch)

    def unexpected_database_check(_):
        pytest.fail("workers must be ready before checking the database")

    monkeypatch.setattr(api, "database_ready", unexpected_database_check)
    client = TestClient(app)
    before = client.get("/v1/openapi.json").content
    assert client.get("/internal/ready").status_code == 503
    with client:
        monkeypatch.setattr(api, "database_ready", lambda _: True)
        assert client.get("/internal/ready").json() == {"status": "ready"}
        active.remove(failed)
        monkeypatch.setattr(api, "database_ready", unexpected_database_check)
        response = client.get("/internal/ready")
        assert response.status_code == 503
        assert response.json() == {"status": "unavailable"}
        active.add(failed)
        monkeypatch.setattr(api, "database_ready", lambda _: False)
        assert client.get("/internal/ready").status_code == 503
        assert client.get("/v1/openapi.json").content == before
    monkeypatch.setattr(api, "database_ready", unexpected_database_check)
    assert client.get("/internal/ready").status_code == 503
