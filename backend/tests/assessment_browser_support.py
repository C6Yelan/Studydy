from contextlib import contextmanager

import runtime.api.app as api
from backend.tests.browser_e2e_runner import browser_app
from learning_adaptation import assessment_sets as sets

from backend.tests.browser_test_support import browser_worker


def assessment_browser_app(fixture, monkeypatch):
    monkeypatch.setattr(api, "runtime_binding", lambda _: {})
    return browser_app(fixture["settings"], fixture["dsn"])


@contextmanager
def assessment_browser_worker(dsn, model_for_work, stop, *, release=None):
    def step():
        work = sets.claim_set_work(dsn=dsn)
        if work is not None:
            sets.execute_set_work(work, dsn=dsn, semantic_call=model_for_work(work))

    with browser_worker(step, stop, release=release) as errors:
        yield errors
