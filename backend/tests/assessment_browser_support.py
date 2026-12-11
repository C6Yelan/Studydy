from contextlib import contextmanager
from threading import Thread

import runtime.api.app as api
from browser_e2e_runner import PORT
from learning_adaptation import assessment_sets as sets


def assessment_browser_app(fixture, monkeypatch):
    monkeypatch.setattr(api, "runtime_binding", lambda _: {})
    return api.create_app(api.ApiSettings(
        profile="local",
        public_origin=f"http://127.0.0.1:{PORT}",
        secure_cookie=False,
        local_config=fixture["settings"],
        dsn=fixture["dsn"],
    ))


@contextmanager
def assessment_browser_worker(dsn, model_for_work, stop, *, release=None):
    errors = []

    def worker():
        while not stop.wait(0.05):
            try:
                work = sets.claim_set_work(dsn=dsn)
                if work is not None:
                    sets.execute_set_work(work, dsn=dsn, semantic_call=model_for_work(work))
            except Exception as error:
                errors.append(type(error).__name__)
                return

    thread = Thread(target=worker)
    thread.start()
    try:
        yield errors
    finally:
        stop.set()
        if release is not None:
            release.set()
        thread.join(timeout=10)

    assert not thread.is_alive()
    assert errors == []
