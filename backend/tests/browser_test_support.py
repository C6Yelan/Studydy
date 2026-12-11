from contextlib import contextmanager
from threading import Thread

import httpx


def block_model_http(monkeypatch):
    def reject(*args, **kwargs):
        raise AssertionError("MODEL_HTTP_NOT_ALLOWED")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reject)


@contextmanager
def browser_worker(step, stop, *, release=None):
    errors = []

    def worker():
        while not stop.wait(0.05):
            try:
                step()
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
