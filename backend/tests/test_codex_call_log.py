"""真 provider HTTP＋假 Codex 子程序；不使用模型、產品 DB 或私人資料。"""

import json
from pathlib import Path
import sys
from uuid import uuid4

import pytest

from test_podcast_process import provider_server, post
from test_podcast_provider import host as provider


def semantics(metadata=None, **request):
    return {"job_id": str(uuid4()), "job_token": str(uuid4()), "task": "material_semantics",
            "prompt": "合成測試資料", "request": request, "schema": {"type": "object"},
            **({"tags": metadata} if metadata is not None else {})}


@pytest.fixture
def fake_codex(monkeypatch, tmp_path):
    monkeypatch.setenv("STUDYDY_CODEX_CALL_LOG", str(tmp_path / "codex-calls.jsonl"))
    executable = tmp_path / "fake-codex"
    marker = tmp_path / "cli-starts.jsonl"
    executable.write_text("#!" + sys.executable + "\n" + r'''
import json, os, pathlib, sys
prompt = sys.stdin.read()
schema = json.loads(pathlib.Path(sys.argv[sys.argv.index('--output-schema')+1]).read_text())
output = pathlib.Path(sys.argv[sys.argv.index('-o')+1])
with open(os.environ['SYNTHETIC_CLI_STARTS'], 'a') as log:
    log.write(json.dumps({'stdin': prompt, 'schema': schema, 'args': sys.argv[1:],
                          'has_token': 'STUDYDY_PODCAST_PROVIDER_TOKEN' in os.environ}) + '\n')
if 'SYNTHETIC_CLI_ERROR' in os.environ:
    sys.stderr.write('ERROR: ' + os.environ['SYNTHETIC_CLI_ERROR'] + ' 私密錯誤原文\n')
    sys.exit(1)
elif 'flaky-cli' in prompt and sum('flaky-cli' in json.loads(line)['stdin'] for line in pathlib.Path(os.environ['SYNTHETIC_CLI_STARTS']).read_text().splitlines()) == 1:
    # 回顯的教材含看似錯誤的字詞；只有 ERROR 行可決定類別。
    sys.stderr.write('user\n私密教材 429 login\nERROR: stream disconnected before completion\n')
    sys.exit(1)
elif 'failed-cli' in prompt:
    output.write_text('私密候選：CLI 失敗但有輸出')
    sys.exit(17)
elif 'invalid-json' in prompt:
    output.write_text('私密候選：這不是 JSON')
else:
    output.write_text(json.dumps({'synthetic': True}))
''', encoding="utf-8")
    executable.chmod(0o700)
    monkeypatch.setenv("STUDYDY_CODEX_BIN", str(executable))
    monkeypatch.setenv("SYNTHETIC_CLI_STARTS", str(marker))
    return marker


def events(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_health_and_semantics_use_authenticated_astra(provider_server, fake_codex, tmp_path):
    body = semantics({"feature": "topic", "material_id": "material-1"}, source="合成來源")
    for path in ("/health", "/semantics"):
        assert post(provider_server, path, body, token="wrong")[0] == 401
    assert post(provider_server, "/health", {}) == (200, {"model": "gpt-6.2-astra"})
    assert not fake_codex.exists()
    assert post(provider_server, "/semantics", body) == (200, {"synthetic": True})
    invocation, = events(fake_codex)
    args = invocation["args"]
    assert args[:4] == ["exec", "--ignore-user-config", "-m", "gpt-6.2-astra"]
    assert args[args.index("-s") + 1] == "read-only" and args[-1] == "-"
    assert {"--skip-git-repo-check", "--ephemeral"} <= set(args)
    configs = {args[i + 1] for i, arg in enumerate(args) if arg == "-c"}
    assert configs == {'model_reasoning_effort="medium"', 'web_search="disabled"',
                       "project_doc_max_bytes=0", "tools.view_image=false", 'history.persistence="none"'}
    disabled = {args[i + 1] for i, arg in enumerate(args) if arg == "--disable"}
    assert disabled == {"shell_tool", "multi_agent", "apps", "plugins", "code_mode",
                        "code_mode_host", "view_image", "image_generation"}
    assert invocation["schema"] == body["schema"] and not invocation["has_token"]
    prompt, request = invocation["stdin"].split("\nINPUT:\n")
    assert prompt == body["prompt"] and json.loads(request) == body["request"]
    directory = Path(args[args.index("-C") + 1])
    assert directory.parent == tmp_path and not directory.exists()
    started, finished = events(tmp_path / "codex-calls.jsonl")
    assert started["counted"] and not finished["counted"]
    assert started["call_id"] == finished["call_id"]
    assert (finished["tags"], finished["model"], finished["outcome"]) == (
        body["tags"], "gpt-6.2-astra", "succeeded"
    )
    assert not list(tmp_path.glob("codex-failure-*.json"))


def test_transient_failure_saved_before_successful_retry(provider_server, fake_codex, tmp_path):
    body = semantics({"feature": "material_analysis", "material_id": "material-1"}, mode="flaky-cli")
    assert post(provider_server, "/semantics", body) == (200, {"synthetic": True})
    path = tmp_path / "codex-calls.jsonl"
    calls = events(path)
    assert [event["event"] for event in calls] == ["started", "finished", "started", "finished"]
    failure = calls[1]
    assert failure["outcome"] == "failed" and failure["failure"] == {"cause": "connection", "exit_code": 1}
    assert calls[3]["outcome"] == "succeeded" and calls[3]["call_id"] != failure["call_id"]
    saved, = tmp_path.glob("codex-failure-*.json")
    value = json.loads(saved.read_text())
    assert saved.stat().st_mode & 0o777 == 0o600 and value["call_id"] == failure["call_id"]
    assert value["request"] == {k: v for k, v in body.items() if k not in {"job_id", "job_token"}}
    assert value["response"] is None and "私密教材" in value["stderr"]
    for private in (body["prompt"], body["job_token"], "私密教材"):
        assert private not in path.read_text()


@pytest.mark.parametrize("message,cause", [
    ("You've hit your usage limit", "usage_limit"), ("HTTP 401 Unauthorized", "auth"),
    ("429 rate limit\nERROR: context window exceeded", "context_window"), ("HTTP 504", "timeout"),
])
def test_permanent_failure_stops_after_one_call(provider_server, fake_codex, tmp_path, monkeypatch, message, cause):
    monkeypatch.setenv("SYNTHETIC_CLI_ERROR", message)
    assert post(provider_server, "/semantics", semantics()) == (502, {"error_code": "CODEX_GENERATION_FAILED"})
    started, finished = events(tmp_path / "codex-calls.jsonl")
    assert started["tags"] is None and finished["failure"] == {"cause": cause, "exit_code": 1}
    assert len(events(fake_codex)) == 1


@pytest.mark.parametrize("mode,count,error,raw", [
    ("invalid-json", 1, "CODEX_RESPONSE_INVALID", "私密候選：這不是 JSON"),
    ("failed-cli", 2, "CODEX_GENERATION_FAILED", "私密候選：CLI 失敗但有輸出"),
])
def test_failed_output_preserves_raw_text_for_each_attempt(provider_server, fake_codex, tmp_path, mode, count, error, raw):
    body = semantics(mode=mode)
    assert post(provider_server, "/semantics", body) == (502, {"error_code": error})
    path = tmp_path / "codex-calls.jsonl"
    failures = [event for event in events(path) if event["outcome"] == "failed"]
    assert len(failures) == len(events(fake_codex)) == count
    for event in failures:
        value = json.loads((tmp_path / f"codex-failure-{event['call_id']}.json").read_text())
        assert value["response"] == raw and value["request"]["request"] == body["request"]
    assert raw not in path.read_text()


def test_spawn_failure_is_not_counted(provider_server, fake_codex, tmp_path, monkeypatch):
    monkeypatch.setenv("STUDYDY_CODEX_BIN", str(tmp_path / "missing"))
    assert post(provider_server, "/semantics", semantics())[0] == 502
    event, = events(tmp_path / "codex-calls.jsonl")
    assert event["outcome"] == "not_started" and not event["counted"]
    assert not fake_codex.exists()


def test_process_timeout_reports_fixed_reason_without_retry(monkeypatch, tmp_path):
    from subprocess import TimeoutExpired

    def expired(args, **kwargs):
        kwargs["started"]()
        raise TimeoutExpired(args, kwargs["timeout"])

    monkeypatch.setattr(provider.podcast_process, "run", expired)
    path = tmp_path / "codex-calls.jsonl"
    with pytest.raises(RuntimeError, match="^CODEX_GENERATION_TIMEOUT$"):
        provider.codex_generate(semantics(), provider.codex_call_log.CallLog(path), timeout=300)
    started, finished = events(path)
    assert started["counted"] and finished["error_code"] == "CODEX_GENERATION_TIMEOUT"
