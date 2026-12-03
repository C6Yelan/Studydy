"""測試站文字切換、保存的模型身分及工作終態，以合成資料走後端與 provider。"""
from copy import deepcopy
import json
from pathlib import Path

import httpx
import pytest

from runtime import local_ai_config, model_calls, provider_http, semantic_service as service
from runtime.material_runtime import (
    MaterialAnalysisError, lock_matches_binding, runtime_binding, runtime_binding_is_valid,
    same_material_runtime, validate_runtime_lock,
)
from test_codex_call_log import events, fake_codex
from test_podcast_process import provider_server


@pytest.fixture
def test_site(monkeypatch):
    # 測試站 Compose 把這份檔案掛載到容器內 runtime-lock.json 的位置。
    path = Path(__file__).resolve().parents[2] / "local_ai/runtime-lock.llama-cpp.json"
    lock = json.loads(path.read_text())
    monkeypatch.setattr(local_ai_config, "_runtime_lock", lambda: lock)
    monkeypatch.setenv("STUDYDY_TEXT_TEST_PROVIDER", "codex-exec-astra")
    return lock


def test_new_runs_record_astra_identity_without_mutating_llama_lock(test_site):
    original = deepcopy(test_site)
    config = local_ai_config.read_local_ai_config_from_environment({"STUDYDY_TEXT_TEST_PROVIDER": "codex-exec-astra"})
    lock = config["runtime_lock"]
    binding = runtime_binding(config)
    assert validate_runtime_lock(lock) == lock
    assert lock["semantic_service"]["api_protocol"] == "codex-exec-astra/v1"
    assert binding["model_id"] == "gpt-6.2-astra" and binding["model_revision"] == "codex-exec:astra-test/v1"
    assert binding["semantic_service"]["server"] == {"package": "codex-exec", "version": "astra-test/v1", "python": "3.12"}
    assert binding["semantic_service"]["max_model_len"] == 65536
    assert runtime_binding_is_valid(binding) and lock_matches_binding(lock, binding)
    assert same_material_runtime(lock, binding, deepcopy(lock), deepcopy(binding))
    off = local_ai_config.read_local_ai_config_from_environment({})
    assert not same_material_runtime(lock, binding, off["runtime_lock"], runtime_binding(off))
    assert test_site == original


@pytest.mark.parametrize("change", [
    {"model_id": "gpt-5.6-luna"}, {"revision": "codex-exec:luna-test/v1"}, {"max_model_len": 272000},
    {"api_protocol": "openai-chat-completions/v1"},
    {"server": {"package": "codex-exec", "version": "luna-test/v1", "python": "3.12"}},
])
def test_wrong_astra_identity_cannot_send(test_site, change):
    lock = local_ai_config.configured_lock()
    lock["semantic_service"].update(change)
    with pytest.raises(MaterialAnalysisError, match="RUNTIME_LOCK_INVALID"):
        validate_runtime_lock(lock)
    with pytest.raises(service.SemanticServiceError, match="SEMANTIC_SERVICE_CONFIG_INVALID"):
        service.preflight_semantic_service(lock)


@pytest.mark.parametrize("switch", [None, "", "codex-exec-luna"])
def test_switch_off_sends_topic_text_to_llama_only(test_site, monkeypatch, switch):
    saved = local_ai_config.configured_lock()
    if switch is None:
        monkeypatch.delenv("STUDYDY_TEXT_TEST_PROVIDER")
    else:
        monkeypatch.setenv("STUDYDY_TEXT_TEST_PROVIDER", switch)
    assert local_ai_config.configured_lock() == test_site
    assert service.text_model_label() == "llama.cpp:" + test_site["semantic_service"]["model_id"]
    monkeypatch.setattr(provider_http, "_host", lambda *a, **k: pytest.fail("sent text to host provider"))
    paths = []

    def llama(request):
        paths.append(request.url.path)
        assert json.loads(request.content)["model"] == test_site["semantic_service"]["model_id"]
        if request.url.path.endswith("/input_tokens"):
            return httpx.Response(200, json={"input_tokens": 100})
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": '{"ok":true}'}}]})

    monkeypatch.setattr(service, "semantic_client", lambda: httpx.Client(transport=httpx.MockTransport(llama)))
    assert provider_http.provider("/semantics", {"prompt": "合成提案", "request": {}, "schema": {}}) == {"ok": True}
    assert paths == ["/v1/chat/completions/input_tokens", "/v1/chat/completions"]
    with pytest.raises(service.SemanticServiceError, match="SEMANTIC_SERVICE_CONFIG_INVALID"):
        service.request_semantics(None, runtime_lock=saved, task="material_review", request={}, response_schema={})


@pytest.mark.parametrize("outcome,reason", [("succeeded", None), ("failed", "RESEARCH_SEARCH_FAILED"), ("cancelled", None)])
def test_astra_calls_receive_backend_tags_and_committed_result(
    test_site, provider_server, fake_codex, tmp_path, monkeypatch, outcome, reason,
):
    monkeypatch.setenv("STUDYDY_ARTIFACT_ROOT", str(tmp_path))
    lock = local_ai_config.configured_lock()
    service.preflight_semantic_service(lock)
    assert service.text_model_label() == "codex-cli/gpt-6.2-astra"
    # 研究工作可跨 worker 步驟；第一步未達終態，第二步才提交結果。
    first = model_calls.start("research", "work", "attempt", "material", "learner")
    try:
        assert provider_http.provider("/semantics", {"task": "search", "prompt": "合成搜尋",
                                     "request": {}, "schema": {"type": "object"}}) == {"synthetic": True}
        assert service.request_semantics(None, runtime_lock=lock, task="material_semantics",
                                         request={}, response_schema={"type": "object"}) == {"synthetic": True}
    finally:
        model_calls.close(first)
    path = tmp_path / "codex-calls.jsonl"
    assert [row["event"] for row in events(path)] == ["started", "finished"] * 2
    second = model_calls.start("research", "work", "attempt", "material", "learner")
    model_calls.completed(outcome, reason)
    model_calls.close(second)
    rows = events(path)
    assert all(row["tags"] == {"feature": "research", "material_id": "material", "work_id": "work",
                               "attempt_id": "attempt", "learner_id": "learner"} for row in rows)
    assert all(row["model"] == "gpt-6.2-astra" for row in rows)
    assert (rows[-1]["event"], rows[-1]["outcome"], rows[-1]["reason"]) == ("work_finished", outcome, reason)
    assert sum(row["counted"] for row in rows) == len(events(fake_codex)) == 2


def test_material_stages_each_join_their_own_tags_to_the_final_result(test_site, provider_server, fake_codex, tmp_path):
    lock = local_ai_config.configured_lock()
    work = model_calls.start("material_analysis", "work", "attempt", "material", "learner")
    try:
        for stage in ("analysis", "review"):
            tags = model_calls.tags(feature="material_" + stage, stage=stage)
            service.request_semantics(None, runtime_lock=lock, task="material_review",
                                      tags=tags, request={}, response_schema={"type": "object"})
        model_calls.completed("succeeded")
    finally:
        model_calls.close(work)
    rows = events(tmp_path / "codex-calls.jsonl")
    assert [row["tags"]["stage"] for row in rows if row["event"] == "started"] == ["analysis", "review"]
    assert [row["tags"] for row in rows if row["event"] == "work_finished"] == [
        row["tags"] for row in rows if row["event"] == "finished"
    ]


def test_astra_preflight_requires_declared_model(test_site, monkeypatch):
    monkeypatch.setattr(provider_http, "provider", lambda *_: {"model": "another-model"})
    with pytest.raises(service.SemanticServiceError, match="SEMANTIC_SERVICE_IDENTITY_MISMATCH"):
        service.preflight_semantic_service(local_ai_config.configured_lock())


@pytest.mark.parametrize("task,reserve", [
    ("material_semantics", 8192), ("material_review", 8192), ("assessment", 16384),
    ("assessment_check", 16384), ("concept_card", 4096),
])
def test_astra_reserves_each_tasks_output_before_dispatch(test_site, monkeypatch, task, reserve):
    import tiktoken

    lock = local_ai_config.configured_lock()
    if task == "concept_card":
        lock[task] = {"prompt": "合成概念卡", "max_tokens": 8192}
    settings = lock["assessment" if task == "assessment_check" else task]
    prompt = settings["check_prompt" if task == "assessment_check" else "prompt"]
    # 加入相同的單 token 單字，跨過模型上限時仍要保留此任務的輸出空間。
    request = {"text": "first"}
    encoding = tiktoken.get_encoding("o200k_base")
    used = len(encoding.encode(prompt + "\nINPUT:\n" + json.dumps(request, ensure_ascii=False)))
    request["text"] += " word" * (65536 - reserve - used)
    sent = []
    monkeypatch.setattr(provider_http, "_host", lambda *args: sent.append(args) or {"ok": True})
    arguments = dict(runtime_lock=lock, task=task, request=request, response_schema={})
    assert service.request_semantics(None, **arguments) == {"ok": True}
    request["text"] += " word"
    with pytest.raises(service.SemanticServiceError, match="SEMANTIC_INPUT_TOO_LARGE"):
        service.request_semantics(None, **arguments)
    assert len(sent) == 1


def test_astra_rejects_returned_output_over_budget(test_site, monkeypatch, tmp_path):
    reply = {"text": " word" * 100}
    monkeypatch.setattr(provider_http, "_host", lambda *_: reply)
    monkeypatch.setenv("STUDYDY_ARTIFACT_ROOT", str(tmp_path))
    work = model_calls.start("note_summary", "work", "attempt", "material", "learner")
    try:
        with pytest.raises(service.SemanticServiceError, match="SEMANTIC_OUTPUT_TOO_LARGE") as failure:
            service.request_semantics(None, runtime_lock=local_ai_config.configured_lock(), task="material_semantics",
                                      request={"input": "synthetic"}, response_schema={}, max_tokens_cap=10)
        model_calls.completed("failed", failure.value.reason_code)
    finally:
        model_calls.close(work)
    record, = (tmp_path / "failures").glob("*.json")
    candidate, = json.loads(record.read_text())["candidates"]
    assert candidate["candidate"] == reply and candidate["request_metadata"]["request"] == {"input": "synthetic"}


def test_astra_material_packing_keeps_small_batches_without_contacting_llama(test_site):
    lock = local_ai_config.configured_lock()
    request = {"sections": [{"evidence": [[1, 1, "paragraph", "fact"], [2, 1, "paragraph", "fact"]]}]}
    assert service.material_request_fits(None, lock, request)
    request["sections"][0]["evidence"][0][-1] = " word" * 4500
    assert not service.material_request_fits(None, lock, request)
    request["sections"][0]["evidence"].pop()
    assert service.material_request_fits(None, lock, request)
