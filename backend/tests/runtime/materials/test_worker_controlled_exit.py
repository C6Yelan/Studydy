"""單 worker 在真實 run/lease 下退出 blocking fake，且維持發布隔離。

對象：runtime.workers 與 runtime.materials.material_processing 的協作式停止。
環境：需隔離 PostgreSQL 與本機 HTTP 替身。
"""

from threading import Event
import sys
from uuid import uuid4

import pytest

from pdf_evidence import material_pipeline
from pdf_evidence.local_ai_process import LocalAIProcess
import runtime.materials.material_processing as processing
import runtime.workers as workers
from runtime.storage.tables import Material, MaterialProcessingRun
from runtime.storage.database import database_session
from backend.tests.inference_test_support import blocked_http
from backend.tests.source_revision_test_support import revisions
from backend.tests.product_fixtures import closed_loop


pytestmark = pytest.mark.integration


@pytest.mark.parametrize("worker_count", [1, 3])
@pytest.mark.parametrize("inference", ["ocr", "semantic"])
@pytest.mark.parametrize("intent", ["cancel", "shutdown", "lost-token"])
def test_material_worker_exits_blocking_inference_and_fences_publication(
    revisions, monkeypatch, inference, intent, worker_count
):
    monkeypatch.setenv("STUDYDY_MATERIAL_WORKERS", str(worker_count))
    from backend.tests.note_test_support import answer

    note_step = workers.material_notes.step
    # 此 HTTP 替身只阻塞教材推論；已排入的筆記仍走真 worker 與受控回答，不能卡住下一份教材。
    monkeypatch.setattr(
        workers.material_notes,
        "step",
        lambda **kwargs: note_step(call=answer, **kwargs),
    )
    learner, material, settings, dsn, add, start, _, _, old, _ = revisions
    second = add(
        "B.pdf",
        ""
        if inference == "ocr"
        else "A queue removes the first inserted element first.",
    )
    run = start([second], "controlled-exit", old["revision"])
    original_analysis = processing.analyze_material
    monkeypatch.setattr(
        processing, "analyze_material", material_pipeline.analyze_material
    )
    monkeypatch.setattr(processing, "_LEASE_HEARTBEAT_SECONDS", 0.05)
    monkeypatch.setattr(workers, "_SHUTDOWN_WAIT_SECONDS", 2)
    # fixture 自行完成 normalization，避免背景 worker 搶走 fixture 正在建立的來源。
    monkeypatch.setattr(workers, "normalize_next", lambda **_: False)
    entered = Event()
    children = []

    def start_child(_settings):
        child = LocalAIProcess(
            [
                sys.executable,
                "-c",
                "import sys, time; sys.stdin.buffer.readline(); time.sleep(600)",
            ],
            request_limit=96 * 1024 * 1024,
            response_limit=100,
        )
        exchange = child._exchange

        def blocked(encoded):
            entered.set()
            return exchange(encoded)

        child._exchange = blocked
        children.append(child)
        return child

    monkeypatch.setattr(material_pipeline, "start_ocr_process", start_child)
    completed = Event()
    results = []
    execute = workers.execute_claimed_material_processing_run

    def record(*args, **kwargs):
        result = execute(*args, **kwargs)
        results.append(result)
        completed.set()
        return result

    monkeypatch.setattr(workers, "execute_claimed_material_processing_run", record)
    with blocked_http(monkeypatch) as server:
        worker = workers.RuntimeWorkers(dsn, settings)
        worker.start()
        try:
            # 等 OCR 子程序或 HTTP 請求確實卡住才發出停止訊號，避免測到尚未開始的取消。
            assert (entered if inference == "ocr" else server.entered).wait(5)
            if intent == "shutdown":
                worker.stop()
            elif intent == "cancel":
                processing.request_material_processing_cancellation(
                    learner.learner_id, run.run_id, update_only=True, dsn=dsn
                )
            else:
                with database_session(dsn) as session:
                    # 換掉工作者身分以模擬租約易手，此時舊工作仍在等待推論。
                    session.get(
                        MaterialProcessingRun, run.run_id
                    ).worker_token = uuid4()
            assert completed.wait(3)
            assert results[0].status == (
                "cancelled" if intent == "cancel" else "running"
            )
            assert results[0].output_binding is None
            with database_session(dsn) as session:
                assert session.get(Material, material).head_revision == old["revision"]
            for child in children:
                assert child._process.poll() is not None
                assert child._process.stdout.closed and child._process.stdin.closed
            if intent == "cancel":
                # 同一個 worker 繼續處理下一份工作，不需重啟程序。
                monkeypatch.setattr(processing, "analyze_material", original_analysis)
                third = add("C.pdf", "A linked list links its nodes with pointers.")
                completed.clear()
                next_run = start([third], "after-cancel", old["revision"])
                assert completed.wait(5)
                assert results[-1].run_id == next_run.run_id
                assert results[-1].status == "succeeded"
            worker.stop()
            worker.stop()
            assert not worker._thread.is_alive()
            before = len(results)
            server.release.set()
            assert len(results) == before
        finally:
            server.release.set()
            for child in children:
                child.abort()
            worker.stop()
