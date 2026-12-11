"""真 HTTP provider 與 DB worker 的驗證重試；模型回應受控，不呼叫真模型。

對象：runtime.voice 的語音工作、失敗重試及句子驗證。
"""

from copy import deepcopy
import json
import stat

import pytest

from backend.tests.product_fixtures import closed_loop
from backend.tests.qa_fixtures import qa_model
from runtime.voice import voice
from backend.tests.podcast_process_test_support import provider_server
from backend.tests.model_fixtures import model_transport
from backend.tests.voice_test_support import setup


pytestmark = pytest.mark.integration


@pytest.mark.parametrize("invalid_attempts", [1, 2])
def test_answer_retry_keeps_original_private_candidate(
    closed_loop, provider_server, monkeypatch, tmp_path, invalid_attempts
):
    owner, _, cid, dsn = setup(closed_loop)
    monkeypatch.setenv("STUDYDY_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    candidate = {
        "segments": [{"text": "\ue200cite\ue202private\ue201", "citations": [0]}],
        "queries": [],
        "missing": "",
    }
    calls = []

    def model(path, body):
        calls.append(body)
        return deepcopy(candidate) if len(calls) <= invalid_attempts else qa_model(body)

    model_transport(monkeypatch, model)
    voice.add_turn(owner, cid, "retry-candidate", "Stack LIFO", dsn=dsn)
    assert voice.step(dsn=dsn)
    turn = voice.read(owner, cid, dsn=dsn)["turns"][0]
    assert turn["status"] == ("ready" if invalid_attempts == 1 else "failed")
    files = list((tmp_path / "artifacts/failures").glob("*.json"))
    assert len(files) == invalid_attempts
    for path in files:
        saved = json.loads(path.read_text())
        assert saved["candidates"][0]["candidate"] == candidate
        assert "segment_empty_after_citation_cleanup" in saved["rejections"]
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert "synthetic-provider-token" not in path.read_text()
    assert "candidates" not in turn and "rejections" not in turn


@pytest.mark.parametrize("failure", ["truncated", "provider", "cancelled"])
def test_truncated_provider_failure_and_cancelled_work_are_not_replayed(
    closed_loop, provider_server, monkeypatch, failure
):
    owner, _, cid, dsn = setup(closed_loop)
    turn = voice.add_turn(owner, cid, "do-not-replay", "Stack LIFO", dsn=dsn)
    calls = []

    def model(path, body):
        calls.append(body)
        if failure == "truncated":
            return json.loads('{"segments": [{"text": "unfinished')
        if failure == "provider":
            raise __import__("httpx").ReadTimeout("synthetic timeout")
        voice.action(owner, cid, turn["turn_id"], "cancel", dsn=dsn)
        return {"segments": [None], "queries": [], "missing": ""}

    model_transport(monkeypatch, model)
    assert voice.step(dsn=dsn)
    saved = voice.read(owner, cid, dsn=dsn)["turns"][0]
    assert len(calls) == 1
    assert saved["status"] == ("cancelled" if failure == "cancelled" else "failed")
    if failure != "cancelled":
        # 文字模型失敗經 semantic_service 回報，回答工作統一記為 VOICE_PROVIDER_FAILED。
        assert saved["error_code"] == "VOICE_PROVIDER_FAILED"
