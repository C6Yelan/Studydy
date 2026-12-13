"""為推論取消測試提供可以暫停回應的本機 HTTP 伺服器。

主要內容：
- 等待請求確實進入伺服器，再由案例觸發取消或放行。
- 離開時釋放等待中的處理器並關閉伺服器。
環境：不需資料庫；需本機 TCP。
"""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace


@contextmanager
def blocked_http(monkeypatch, *, path="/v1/chat/completions", body=False):
    state = SimpleNamespace(entered=Event(), release=Event(), requests=[])

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            state.requests.append(self.path)
            payload = json.dumps(
                {
                    "count": 50,
                    "max_model_len": json.loads(
                        (
                            Path(__file__).parents[2] / "local_ai/runtime-lock.json"
                        ).read_text()
                    )["semantic_service"]["max_model_len"],
                }
                if self.path == "/tokenize"
                else {
                    "choices": [
                        {"finish_reason": "stop", "message": {"content": '{"ok":true}'}}
                    ]
                }
            ).encode()
            blocking = self.path == path
            # 同一個替身可卡在回應標頭之前或內文途中，分別測試兩個讀取階段的取消。
            if blocking and not body:
                state.entered.set()
                state.release.wait()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                if blocking and body:
                    self.wfile.write(payload[:1])
                    self.wfile.flush()
                    state.entered.set()
                    state.release.wait()
                    payload = payload[1:]
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.delenv("VLLM_API_KEY", raising=False)
    monkeypatch.setenv(
        "STUDYDY_SEMANTIC_BASE_URL", f"http://127.0.0.1:{server.server_port}"
    )
    try:
        yield state
    finally:
        state.release.set()
        server.shutdown()
        server.server_close()
        thread.join(2)
