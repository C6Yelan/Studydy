"""預覽正式前端建置，執行指定的 Playwright spec。

用法：從 repo 根執行 python -m backend.tests.browser_e2e_runner，以預設的知識地圖 mock spec 驗證前端。整合案例會直接指定 spec 給 main。
前端 → Vite 預覽與 Playwright；整合案例經 local_api 呼叫 runtime.api.app，需隔離 PostgreSQL。預設 mock spec 不需資料庫。
"""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import signal
import socket
import subprocess
import threading
import time
from urllib.request import urlopen
from uuid import uuid4

import uvicorn

import pytest


pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
VITE = FRONTEND / "node_modules/.bin/vite"
PLAYWRIGHT = FRONTEND / "node_modules/.bin/playwright"
PORT = int(os.environ.get("STUDYDY_E2E_FRONTEND_PORT", "4390"))
API_PORT = int(os.environ.get("STUDYDY_E2E_API_PORT", "8209"))


def browser_app(settings, dsn):
    from runtime.api import app as api_app

    return api_app.create_app(
        api_app.ApiSettings(
            profile="local",
            public_origin=f"http://127.0.0.1:{PORT}",
            secure_cookie=False,
            local_config=settings,
            dsn=dsn,
        )
    )


def _port_is_free() -> bool:
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind(("127.0.0.1", PORT))
            return True
        except OSError:
            return False


def _stop(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=10)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()


@contextmanager
def local_api(app):
    """真 DB browser 測試共用專屬 API socket，不啟動模型 worker。"""
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", API_PORT))
        server = uvicorn.Server(
            uvicorn.Config(app, lifespan="off", log_level="error", access_log=False)
        )
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [listener]}, daemon=True
        )
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while (
                not server.started and thread.is_alive() and time.monotonic() < deadline
            ):
                time.sleep(0.05)
            assert server.started
            yield
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive()


def main(
    spec: str = "e2e/mock/knowledge-map/knowledge-map-details.spec.ts", *, timeout_seconds: int = 120
) -> int:
    if not _port_is_free():
        print("BROWSER_E2E_PORT_OCCUPIED")
        return 1
    environment = os.environ.copy()
    environment["STUDYDY_E2E_BASE_URL"] = f"http://127.0.0.1:{PORT}"
    environment["STUDYDY_E2E_API_ORIGIN"] = f"http://127.0.0.1:{API_PORT}"
    environment["STUDYDY_E2E_HARNESS_ID"] = f"studydy-e2e-{uuid4().hex}"
    vite_command = [str(VITE), "preview"]
    if dist := environment.get("STUDYDY_E2E_FRONTEND_DIST"):
        vite_command.extend(("--outDir", dist))
    vite_command.extend(("--host", "127.0.0.1", "--port", str(PORT), "--strictPort"))
    vite = subprocess.Popen(
        vite_command,
        cwd=FRONTEND,
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if vite.poll() is not None:
                return 1
            try:
                with urlopen(f"http://127.0.0.1:{PORT}", timeout=0.5):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            return 1
        # api e2e 的 fixture 共用同一個後端與 DB，不能平行；mock 依程序可用核心數分配，包含 taskset 的限制。
        workers = []
        if spec.startswith("e2e/mock"):
            cores = (
                len(os.sched_getaffinity(0))
                if hasattr(os, "sched_getaffinity")
                else os.cpu_count() or 1
            )
            workers = [f"--workers={max(1, cores // 2)}"]
        completed = subprocess.run(
            [str(PLAYWRIGHT), "test", spec, *workers],
            cwd=FRONTEND,
            env=environment,
            check=False,
            timeout=timeout_seconds,
        )
        return completed.returncode
    finally:
        _stop(vite)


if __name__ == "__main__":
    raise SystemExit(main())
