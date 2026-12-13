"""只使用本機 HTTP stub／小型 child，驗證推論等待可取消且不設總時限。

對象：runtime.infra.semantic_service 與 pdf_evidence.local_ai_process 的等待和子程序清理。
環境：不需資料庫。
"""

import json
from pathlib import Path
import sys
from threading import Event, Thread, enumerate as threads

import pytest

from backend.tests.inference_test_support import blocked_http

from pdf_evidence.local_ai_process import LocalAIProcess
from runtime.infra.semantic_service import request_semantics, semantic_client


class Cancelled(RuntimeError):
    pass


def check(event):
    if event.is_set():
        raise Cancelled()


def semantic_request(cancel, task="assessment"):
    lock = json.loads(
        (Path(__file__).parents[4] / "local_ai/runtime-lock.json").read_text()
    )
    with semantic_client(environment={}) as client:
        assert client.timeout.read is None
        assert client.timeout.connect == 5
        return request_semantics(
            client,
            runtime_lock=lock,
            task=task,
            request={},
            response_schema={},
            cancellation_check=lambda: check(cancel),
        )


@pytest.mark.parametrize(
    "task", ["material_semantics", "material_review", "assessment", "assessment_check"]
)
@pytest.mark.parametrize(
    "path,body",
    [
        ("/tokenize", False),
        ("/v1/chat/completions", False),
        ("/v1/chat/completions", True),
    ],
)
def test_semantic_cancellation_interrupts_headers_and_body_without_waiting_for_remote(
    monkeypatch, task, path, body
):
    cancel = Event()
    results = []

    def run():
        try:
            results.append(semantic_request(cancel, task))
        except Cancelled:
            results.append("cancelled")

    with blocked_http(monkeypatch, path=path, body=body) as server:
        thread = Thread(target=run, daemon=True)
        thread.start()
        try:
            assert server.entered.wait(3)
            cancel.set()
            thread.join(2)
            assert not thread.is_alive()
            assert results == ["cancelled"]
            assert not server.release.is_set()  # 遠端 stub 尚未完成，本地已退出。
            assert not any(t.name == "studydy-semantic-cancellation" for t in threads())
        finally:
            server.release.set()
            thread.join(3)
    assert results == ["cancelled"]


def test_normal_semantic_wait_survives_many_cancellation_checks(monkeypatch):
    cancel = Event()
    results = []
    with blocked_http(monkeypatch) as server:
        thread = Thread(
            target=lambda: results.append(semantic_request(cancel)), daemon=True
        )
        thread.start()
        try:
            assert server.entered.wait(3)
            thread.join(0.4)
            assert thread.is_alive() and results == []
            server.release.set()
            thread.join(3)
            assert results == [{"ok": True}]
        finally:
            server.release.set()
            thread.join(3)


@pytest.mark.parametrize("cancelled", [True, False])
@pytest.mark.parametrize("phase", ["read", "write"])
def test_ocr_wait_aborts_owned_child_only_on_cancellation(tmp_path, cancelled, phase):
    ready, release = tmp_path / "ready", tmp_path / "release"
    code = (
        "import pathlib, sys, time\n"
        + ("sys.stdin.buffer.readline()\n" if phase == "read" else "")
        + f"pathlib.Path({str(ready)!r}).touch()\n"
        f"while not pathlib.Path({str(release)!r}).exists(): time.sleep(.01)\n"
        + ("sys.stdin.buffer.readline()\n" if phase == "write" else "")
        + 'print("{}", flush=True)\n'
    )
    child = LocalAIProcess(
        [sys.executable, "-c", code], request_limit=2_000_000, response_limit=100
    )
    cancel, entered = Event(), Event()
    results = []

    def cancellation_check():
        if ready.exists():
            entered.set()
        check(cancel)

    def run():
        try:
            results.append(
                child.request(
                    {"data": "x" * 1_000_000} if phase == "write" else {},
                    cancellation_check=cancellation_check,
                )
            )
        except Cancelled:
            results.append("cancelled")

    thread = Thread(target=run, daemon=True)
    thread.start()
    try:
        assert entered.wait(3)
        thread.join(0.3)
        assert thread.is_alive() and child._process.poll() is None
        if cancelled:
            cancel.set()
        else:
            release.touch()
        thread.join(2)
        assert not thread.is_alive()
        assert results == (["cancelled"] if cancelled else [{}])
        child.close()
        child.abort()
        child.close()
        assert child._process.poll() is not None
        assert child._process.stdin.closed and child._process.stdout.closed
    finally:
        child.abort()
        thread.join(3)
