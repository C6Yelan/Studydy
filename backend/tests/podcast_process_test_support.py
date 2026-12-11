"""為 Podcast、語音與取消測試啟動受控的本機 provider。

主要內容：
- 用實際 HTTP 和小型子程序模擬佇列、合成與阻塞。
- 提供等待狀態及查詢子程序是否仍存活的工具。
環境：不需資料庫；需本機 TCP。
"""

from http.server import ThreadingHTTPServer
import importlib.util
from pathlib import Path
from threading import Thread
import time

import pytest

spec = importlib.util.spec_from_file_location(
    "podcast_provider",
    Path(__file__).resolve().parents[2] / "ops/podcast/provider.py",
)
provider = importlib.util.module_from_spec(spec)
spec.loader.exec_module(provider)


def wait_until(predicate, timeout=6):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    assert predicate(), "operation did not finish within the test deadline"


def alive(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
    except (FileNotFoundError, ProcessLookupError):
        return False


@pytest.fixture
def provider_server(monkeypatch, tmp_path):
    monkeypatch.setenv("STUDYDY_PODCAST_PROVIDER_TOKEN", "synthetic-provider-token")
    server = ThreadingHTTPServer(("127.0.0.1", 0), provider.Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setenv("STUDYDY_PODCAST_PROVIDER_URL", base)
    try:
        yield base
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
