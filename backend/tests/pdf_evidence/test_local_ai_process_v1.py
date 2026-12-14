"""驗證 pdf_evidence.local_ai_process 與本機辨識子程序的通訊及清理。

測試情境：
- 限制逐行 JSON 通訊大小並注入指定的模型快取路徑。
- 子程序不得繼承憑證，關閉失敗仍要回收程序。
環境：不需資料庫；使用合成子程序。
"""

import sys

import pytest

from pdf_evidence.local_ai_process import LocalAIError, LocalAIProcess


def test_bounded_ndjson_pipe_and_clean_exit():
    code = (
        "import json, sys\n"
        "value = json.loads(sys.stdin.buffer.readline())\n"
        "print(json.dumps({'request_id': value['request_id']}), flush=True)\n"
    )
    child = LocalAIProcess(
        [sys.executable, "-c", code], request_limit=100, response_limit=100
    )
    assert child.request({"request_id": "public"}) == {"request_id": "public"}
    child.close()
    child.close()


def test_ocr_child_uses_configured_cache_without_inheriting_credentials(
    tmp_path, monkeypatch
):
    cache = tmp_path / "huggingface"
    monkeypatch.setenv("HF_HOME", str(cache))
    monkeypatch.setenv("HF_TOKEN", "synthetic-secret")
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    code = (
        "import json, os, pathlib, sys\n"
        "sys.stdin.buffer.readline()\n"
        "pathlib.Path(os.environ['HF_HOME']).mkdir()\n"
        "print(json.dumps({'offline': os.environ['HF_HUB_OFFLINE'], "
        "'has_token': 'HF_TOKEN' in os.environ}), flush=True)\n"
    )
    child = LocalAIProcess(
        [sys.executable, "-c", code], request_limit=100, response_limit=100
    )
    try:
        assert child.request({}) == {"offline": "1", "has_token": False}
        assert cache.is_dir()
        child.close()
    finally:
        child.abort()


@pytest.mark.parametrize(
    "code,error",
    [
        pytest.param(
            "import sys, time\nsys.stdin.buffer.read()\ntime.sleep(10)",
            "CHILD_TIMEOUT",
            id="stdin-eof-timeout",
        ),
        pytest.param("raise SystemExit(7)", "CHILD_EXITED", id="nonzero-exit"),
    ],
)
def test_child_close_reports_failure_reaps_child_and_can_repeat(
    monkeypatch, code, error
):
    import pdf_evidence.local_ai_process as process_module

    if error == "CHILD_TIMEOUT":
        monkeypatch.setattr(process_module, "_OCR_CLOSE_TIMEOUT_SECONDS", 0.02)
    child = LocalAIProcess(
        [sys.executable, "-c", code], request_limit=100, response_limit=100
    )
    with pytest.raises(LocalAIError, match=error):
        child.close()
    assert child._process.poll() is not None
    child.close()
