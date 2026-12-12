"""驗證 runtime.infra.semantic_service 的模型請求與運行契約。

測試情境：
- 各任務共用設定的模型端點，錯誤契約在連線前拒絕。
- 驗證上下文預算、輸出保留空間與容量升級對舊版綁定的影響。
環境：不需資料庫，HTTP 回應由測試提供。
"""

import json

import httpx
import pytest

from backend.tests.model_fixtures import _chat, _lock
from runtime.infra.semantic_service import (
    SemanticServiceError,
    material_request_fits,
    preflight_semantic_service,
    request_semantics,
)


def test_gemma_64k_capacity_upgrade_preserves_old_binding_and_rejects_downgrade():
    from copy import deepcopy
    from runtime.infra.material_runtime import (
        runtime_binding,
        runtime_binding_is_valid,
        same_material_runtime,
    )
    from runtime.infra.material_runtime import validate_runtime_lock
    from runtime.infra.local_ai_config import read_local_ai_config_from_environment

    old = read_local_ai_config_from_environment({})
    old["runtime_lock"] = _lock()
    new = deepcopy(old)
    new["runtime_lock"]["semantic_service"]["max_model_len"] = 65536
    validate_runtime_lock(new["runtime_lock"])
    before = deepcopy(old)
    old_binding, new_binding = runtime_binding(old), runtime_binding(new)
    assert runtime_binding_is_valid(old_binding) and runtime_binding_is_valid(
        new_binding
    )
    assert same_material_runtime(
        old["runtime_lock"], old_binding, new["runtime_lock"], new_binding
    )
    assert not same_material_runtime(
        new["runtime_lock"], new_binding, old["runtime_lock"], old_binding
    )
    assert old == before


@pytest.mark.parametrize("count,fits", [(28672, True), (28673, False)])
def test_gemma_64k_still_reserves_material_output_room(count, fits):
    lock = _lock()
    lock["semantic_service"]["max_model_len"] = 65536
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={"count": count, "max_model_len": 65536},
            )
        )
    ) as client:
        assert (
            material_request_fits(
                client,
                lock,
                {"sections": [{"evidence": [[0, 1, "paragraph", "Fact"]]}]},
            )
            is fits
        )


@pytest.mark.parametrize("field", ["max_tokens", "check_max_tokens"])
@pytest.mark.parametrize("value", [0, -1, True, "16384", 32769])
def test_assessment_budget_must_be_an_integer_within_context(field, value):
    from runtime.infra.material_runtime import (
        MaterialAnalysisError,
        validate_runtime_lock,
    )

    lock = _lock()
    lock["assessment"][field] = value
    with pytest.raises(MaterialAnalysisError, match="RUNTIME_LOCK_INVALID"):
        validate_runtime_lock(lock)


@pytest.mark.parametrize("task", ["assessment", "assessment_check"])
@pytest.mark.parametrize("count,fits", [(16384, True), (16385, False)])
def test_assessment_budget_checks_input_plus_output_before_generation(
    task, count, fits
):
    calls = []

    def respond(request):
        calls.append(request.url.path)
        if request.url.path == "/tokenize":
            return httpx.Response(200, json={"count": count, "max_model_len": 32768})
        assert json.loads(request.content)["max_tokens"] == 16384
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": '{"ok":true}'},
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        arguments = dict(
            runtime_lock=_lock(), task=task, request={}, response_schema={}
        )
        if fits:
            assert request_semantics(client, **arguments) == {"ok": True}
        else:
            with pytest.raises(SemanticServiceError, match="SEMANTIC_INPUT_TOO_LARGE"):
                request_semantics(client, **arguments)
    assert calls.count("/v1/chat/completions") == int(fits)


@pytest.mark.parametrize(
    "task, count, budget",
    [
        pytest.param("material_semantics", 50, 32718, id="material_semantics"),
        pytest.param("material_review", 50, 32718, id="material_review"),
        pytest.param("assessment", 50, 32718, id="assessment"),
        pytest.param("assessment_check", 50, 32718, id="assessment_check"),
        pytest.param("material_semantics", 1536, 31232, id="count_1536"),
        pytest.param("material_semantics", 6000, 26768, id="count_6000"),
        pytest.param("material_semantics", 15000, 17768, id="count_15000"),
    ],
)
def test_tasks_share_configured_http_wire(task, count, budget):
    from copy import deepcopy

    lock = _lock()
    lock["semantic_service"].update(
        model_id="example/semantic-model", revision="a" * 40
    )
    original = deepcopy(lock)
    schema = {
        "type": "object",
        "properties": {"ok": {"type": "boolean"}},
        "required": ["ok"],
        "additionalProperties": False,
    }
    requests = []

    def respond(request):
        body = json.loads(request.content)
        requests.append((request.url.path, body))
        assert body["model"] == "example/semantic-model"
        assert body["chat_template_kwargs"] == {
            "enable_thinking": task in {"assessment", "assessment_check"}
        }
        if request.url.path == "/tokenize":
            return httpx.Response(200, json={"count": count, "max_model_len": 32768})
        assert body["max_tokens"] == budget
        assert [body[k] for k in ("temperature", "top_p", "top_k")] == [1.0, 0.95, 64]
        assert body["response_format"]["json_schema"]["name"] == task
        assert body["response_format"]["json_schema"]["schema"] == schema
        assert "reasoning_effort" not in body
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": '{"ok":true}',
                            "reasoning_content": "Separate reasoning field",
                        },
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        response = request_semantics(
            client,
            runtime_lock=lock,
            task=task,
            request={},
            response_schema=schema,
        )
        assert response == {"ok": True}
    assert [path for path, _ in requests] == ["/tokenize", "/v1/chat/completions"]
    assert requests[0][1]["messages"] == requests[1][1]["messages"]
    assert lock == original


@pytest.mark.parametrize(
    "model,context,extra_model,accepted",
    [
        ("example/semantic-model", 32768, False, True),
        ("example/wrong-model", 32768, False, False),
        ("example/semantic-model", 16384, False, False),
        ("example/semantic-model", 32768, True, False),
    ],
)
def test_preflight_checks_configured_model_and_service_identity(
    model, context, extra_model, accepted
):
    from runtime.infra.material_runtime import validate_runtime_lock

    lock = _lock()
    lock["semantic_service"].update(
        model_id="example/semantic-model", revision="a" * 40
    )
    assert validate_runtime_lock(lock) is lock

    def respond(request):
        if request.url.path == "/health":
            return httpx.Response(200)
        if request.url.path == "/version":
            return httpx.Response(200, json={"version": "0.28.0"})
        if request.url.path == "/v1/models":
            models = [{"id": model, "max_model_len": context}]
            if extra_model:
                models.append({"id": "example/second-model", "max_model_len": 32768})
            return httpx.Response(200, json={"data": models})
        assert request.url.path == "/tokenize"
        assert json.loads(request.content)["model"] == "example/semantic-model"
        return httpx.Response(200, json={"count": 1, "max_model_len": 32768})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        if accepted:
            preflight_semantic_service(lock, client=client)
        else:
            with pytest.raises(
                SemanticServiceError, match="SEMANTIC_SERVICE_IDENTITY_MISMATCH"
            ):
                preflight_semantic_service(lock, client=client)


@pytest.mark.parametrize("count, fits", [(24576, True), (24577, False)])
def test_independent_packing_reserves_more_output_room_than_generation(count, fits):
    requests = []

    def respond(request):
        body = json.loads(request.content)
        requests.append((request.url.path, body))
        if request.url.path == "/tokenize":
            return httpx.Response(200, json={"count": count, "max_model_len": 32768})
        assert body["max_tokens"] == 8192  # 第一次與截斷後的重試都在 8192 上限內
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "length",
                        "message": {"content": '{"concepts":[]}'},
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        arguments = {
            "runtime_lock": _lock(),
            "task": "material_semantics",
            "request": {"sections": [{"evidence": [[0, 1, "code", "x"]]}]},
            "response_schema": {},
        }
        assert not material_request_fits(client, _lock(), arguments["request"])
        reason = "SEMANTIC_OUTPUT_TRUNCATED" if fits else "SEMANTIC_INPUT_TOO_LARGE"
        with pytest.raises(SemanticServiceError, match=reason):
            request_semantics(client, **arguments)
    assert requests[0][1]["messages"] == requests[2][1]["messages"]
    template = {"enable_thinking": False}
    assert requests[0][1]["chat_template_kwargs"] == template
    assert requests[1][1]["chat_template_kwargs"] == template
    if fits:
        assert requests[2][1]["chat_template_kwargs"] == template
    assert sum(path == "/v1/chat/completions" for path, _ in requests) == 2 * int(fits)


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        ("offline", "SEMANTIC_SERVICE_UNAVAILABLE"),
        ("timeout", "SEMANTIC_SERVICE_TIMEOUT"),
        ("http503", "SEMANTIC_SERVICE_UNAVAILABLE"),
    ],
)
def test_offline_ai_requests_report_fixed_service_error(failure, reason, monkeypatch):
    monkeypatch.setattr("runtime.infra.semantic_service.SERVICE_WAIT_SECONDS", 0)

    def respond(request):
        if failure == "offline":
            raise httpx.ConnectError("offline", request=request)
        if failure == "timeout":
            raise httpx.ReadTimeout("timeout", request=request)
        return httpx.Response(503)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(SemanticServiceError) as caught:
            request_semantics(
                client,
                runtime_lock=_lock(),
                task="assessment",
                request={},
                response_schema={},
            )
    assert caught.value.reason_code == reason


@pytest.mark.parametrize(
    "field,value",
    [
        ("model_id", ""),
        ("revision", " "),
        ("base_url", "http://127.0.0.1:18001"),
        ("base_url", "http://example.test:8000"),
        ("max_model_len", 16384),
        ("max_num_seqs", 2),
    ],
)
def test_wrong_contract_is_rejected_by_lock_and_client_before_network(field, value):
    """模型身分不可為空；服務網路位置與能力限制仍在呼叫前檢查。"""
    from runtime.infra.material_runtime import (
        MaterialAnalysisError,
        validate_runtime_lock,
    )

    lock = _lock()
    validate_runtime_lock(lock)
    lock["semantic_service"][field] = value
    with pytest.raises(MaterialAnalysisError, match="RUNTIME_LOCK_INVALID"):
        validate_runtime_lock(lock)

    def forbidden(_request):
        pytest.fail("invalid lock must not contact the service")

    with httpx.Client(transport=httpx.MockTransport(forbidden)) as client:
        with pytest.raises(
            SemanticServiceError, match="SEMANTIC_SERVICE_CONFIG_INVALID"
        ):
            preflight_semantic_service(lock, client=client)


@pytest.mark.parametrize(
    "field, value",
    [
        ("request_schema", "material-block-request/v1"),
        ("response_schema", "material-block-response/v1"),
        ("spoken_policy", None),
    ],
)
def test_runtime_lock_rejects_outdated_material_contract(field, value):
    from copy import deepcopy
    from runtime.infra.material_runtime import (
        MaterialAnalysisError,
        validate_runtime_lock,
    )

    lock = _lock()
    validate_runtime_lock(lock)
    if value is None:
        del lock["material_semantics"][field]
    else:
        lock["material_semantics"][field] = value
    before = deepcopy(lock)
    with pytest.raises(MaterialAnalysisError, match="RUNTIME_LOCK_INVALID"):
        validate_runtime_lock(lock)
    assert lock == before


@pytest.mark.parametrize(
    "endpoint", ["http://gemma:8000", "https://model.example.test"]
)
def test_deployment_endpoint_routes_all_requests_without_rewriting_snapshot(
    monkeypatch, endpoint
):
    from copy import deepcopy
    from runtime.infra.semantic_service import _headers

    lock = _lock()
    before = deepcopy(lock)
    monkeypatch.setenv("STUDYDY_SEMANTIC_BASE_URL", endpoint)
    requests = []

    def respond(request):
        requests.append(request)
        assert str(request.url).startswith(endpoint + "/")
        assert request.headers["Authorization"] == "Bearer synthetic-key"
        if request.url.path == "/health":
            return httpx.Response(200)
        if request.url.path == "/version":
            return httpx.Response(
                200, json={"version": lock["semantic_service"]["server"]["version"]}
            )
        if request.url.path == "/v1/models":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": lock["semantic_service"]["model_id"],
                            "max_model_len": 32768,
                        }
                    ]
                },
            )
        if request.url.path == "/tokenize":
            return httpx.Response(200, json={"count": 50, "max_model_len": 32768})
        assert request.url.path == "/v1/chat/completions"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"finish_reason": "stop", "message": {"content": '{"ok":true}'}}
                ]
            },
        )

    with httpx.Client(
        transport=httpx.MockTransport(respond),
        headers=_headers({"VLLM_API_KEY": "synthetic-key"}),
    ) as client:
        preflight_semantic_service(lock, client=client)
        assert material_request_fits(client, lock, {"sections": []})
        assert request_semantics(
            client, runtime_lock=lock, task="assessment", request={}, response_schema={}
        ) == {"ok": True}
    assert {request.url.path for request in requests} == {
        "/health",
        "/version",
        "/v1/models",
        "/tokenize",
        "/v1/chat/completions",
    }
    assert lock == before
    assert _headers({"VLLM_API_KEY": ""}) == {}


@pytest.mark.parametrize(
    "endpoint",
    [
        "",
        "file:///tmp/model",
        "http://user:secret@model:8000",
        "http://model:8000/v1",
        "http://model:8000?key=secret",
        "http://model:8000\n",
        "http://model:99999",
    ],
)
def test_invalid_deployment_endpoint_fails_before_network(monkeypatch, endpoint):
    monkeypatch.setenv("STUDYDY_SEMANTIC_BASE_URL", endpoint)

    def forbidden(_request):
        pytest.fail("invalid deployment endpoint must not contact a service")

    with httpx.Client(transport=httpx.MockTransport(forbidden)) as client:
        with pytest.raises(
            SemanticServiceError, match="^SEMANTIC_SERVICE_CONFIG_INVALID$"
        ):
            preflight_semantic_service(_lock(), client=client)


def test_saved_fixed_budget_remains_the_request_ceiling():
    lock = _lock()
    lock["material_semantics"]["max_tokens"] = 8192

    def respond(request):
        if request.url.path == "/tokenize":
            return httpx.Response(200, json={"count": 1000, "max_model_len": 32768})
        assert json.loads(request.content)["max_tokens"] == 8192
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": '{"ok":true}'},
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        request_semantics(
            client,
            runtime_lock=lock,
            task="material_semantics",
            request={},
            response_schema={},
        )


@pytest.mark.parametrize("task", ["material_semantics", "material_review"])
@pytest.mark.parametrize("count,fits", [(24576, True), (24577, False)])
def test_analysis_reserves_output_without_dropping_input(task, count, fits):
    generated = []

    def respond(request):
        if request.url.path == "/tokenize":
            return httpx.Response(200, json={"count": count, "max_model_len": 32768})
        body = json.loads(request.content)
        assert body["max_tokens"] == 8192
        assert "whole source" in body["messages"][0]["content"]
        generated.append(body)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": '{"ok":true}'},
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        kwargs = dict(
            runtime_lock=_lock(),
            task=task,
            request={"source": "whole source"},
            response_schema={},
        )
        if fits:
            request_semantics(client, **kwargs)
        else:
            with pytest.raises(SemanticServiceError, match="SEMANTIC_INPUT_TOO_LARGE"):
                request_semantics(client, **kwargs)
    assert len(generated) == int(fits)


def test_truncation_archives_only_safe_phase_and_token_metadata(monkeypatch):
    from runtime.storage.analysis_archive import AnalysisArchive

    secret = "private source and reasoning must never be in failure metadata"

    def respond(request):
        if request.url.path == "/tokenize":
            return httpx.Response(200, json={"count": 12000, "max_model_len": 32768})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "length",
                        "message": {"content": secret, "reasoning_content": secret},
                    }
                ],
                "usage": {
                    "prompt_tokens": 12000,
                    "completion_tokens": 20768,
                    "total_tokens": 32768,
                    "private": secret,
                },
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(SemanticServiceError) as caught:
            request_semantics(
                client,
                runtime_lock=_lock(),
                task="material_review",
                request={"source": secret},
                response_schema={},
            )
    assert str(caught.value) == "SEMANTIC_OUTPUT_TRUNCATED"
    saved = {}
    monkeypatch.setattr(
        AnalysisArchive,
        "_write",
        lambda self, name, value, **kwargs: saved.update({name: value}),
    )
    AnalysisArchive.__new__(AnalysisArchive).save_failure(caught.value)
    # 失敗紀錄來自截斷後以 8192 上限重試的那一次。
    assert saved["failure.json"]["semantic_request"] == {
        "task": "material_review",
        "input_tokens": 12000,
        "max_tokens": 8192,
        "finish_reason": "length",
        "prompt_tokens": 12000,
        "completion_tokens": 20768,
        "total_tokens": 32768,
        "response_validation": "candidate_output_truncated",
    }
    assert secret not in json.dumps(saved)


def test_truncation_retries_once_with_smaller_output_ceiling():
    requests = []
    with _chat(
        [("length", '{"a":"研究研究'), ("stop", '{"ok":true}')], requests
    ) as client:
        result = request_semantics(
            client,
            runtime_lock=_lock(),
            task="material_review",
            request={},
            response_schema={},
        )
    assert result == {"ok": True}
    assert requests == [20768, 8192]


@pytest.mark.parametrize(
    "text, source, retried",
    [
        ("資料分布分布分布", "資料分布", True),
        ("matching matching matching rule", "matching rule", True),
        ("資料分布分布分布", "原文寫作資料分布分布分布", False),
        ("一個一個處理", "處理", False),
        ("their own way", "way", False),
        # 兩次相鄰是正常斷詞：may use the User Datagram Protocol → 可以使用使用者數據報協定。
        ("可以使用使用者數據報協定", "may use the User Datagram Protocol", False),
        ("自身價格彈性（own-price elasticities）", "The elasticities are", False),
    ],
)
def test_runaway_repetition_retries_once_unless_in_source(text, source, retried):
    requests = []
    first = json.dumps({"text": text}, ensure_ascii=False)
    with _chat([("stop", first), ("stop", '{"text":"ok"}')], requests) as client:
        result = request_semantics(
            client,
            runtime_lock=_lock(),
            task="material_review",
            request={"source": source},
            response_schema={},
        )
    assert len(requests) == (2 if retried else 1)
    assert result == ({"text": "ok"} if retried else {"text": text})


def test_truncation_retry_rejects_degenerate_result():
    requests = []
    with _chat(
        [("length", "{"), ("stop", '{"text":"分布分布分布"}')], requests
    ) as client:
        with pytest.raises(SemanticServiceError, match="SEMANTIC_GENERATION_FAILED"):
            request_semantics(
                client,
                runtime_lock=_lock(),
                task="material_review",
                request={},
                response_schema={},
            )
    assert requests == [20768, 8192]


def test_unavailable_service_waits_with_backoff_then_continues(monkeypatch):
    import runtime.infra.semantic_service as service

    clock = [0.0]
    monkeypatch.setattr(service.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        service.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds)
    )
    failures = []
    checks = []

    def respond(request):
        if len(failures) < 3:
            failures.append(clock[0])
            raise httpx.ConnectError("down", request=request)
        if request.url.path == "/tokenize":
            return httpx.Response(200, json={"count": 10, "max_model_len": 32768})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"finish_reason": "stop", "message": {"content": '{"ok":true}'}}
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert request_semantics(
            client,
            runtime_lock=_lock(),
            task="assessment",
            request={},
            response_schema={},
            cancellation_check=lambda: checks.append(1),
        ) == {"ok": True}
    assert failures == [0, 5, 15]
    assert checks


def test_unavailable_service_gives_up_after_wait_ceiling(monkeypatch):
    import runtime.infra.semantic_service as service

    clock = [0.0]
    monkeypatch.setattr(service.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        service.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds)
    )
    attempts = []

    def respond(request):
        attempts.append(clock[0])
        return httpx.Response(503)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(SemanticServiceError, match="SEMANTIC_SERVICE_UNAVAILABLE"):
            request_semantics(
                client,
                runtime_lock=_lock(),
                task="assessment",
                request={},
                response_schema={},
            )
    assert attempts[-1] == service.SERVICE_WAIT_SECONDS
    assert (
        max(b - a for a, b in zip(attempts, attempts[1:]))
        == service.SERVICE_WAIT_MAX_DELAY
    )


def test_client_errors_are_not_waited_on(monkeypatch):
    attempts = []

    def respond(request):
        attempts.append(1)
        return httpx.Response(400)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(SemanticServiceError, match="SEMANTIC_SERVICE_UNAVAILABLE"):
            request_semantics(
                client,
                runtime_lock=_lock(),
                task="assessment",
                request={},
                response_schema={},
            )
    assert attempts == [1]


@pytest.mark.parametrize(
    "finish,content,error",
    [
        ("stop", '{"ok":true}', None),
        ("length", '{"ok":', "SEMANTIC_OUTPUT_TRUNCATED"),
        ("stop", '{"ok":', "SEMANTIC_RESPONSE_INVALID"),
    ],
)
def test_read_budget_and_per_attempt_diagnostics_preserve_failed_candidates(
    finish, content, error
):
    from copy import deepcopy

    lock = _lock()
    before = deepcopy(lock)
    diagnostics = []
    payload = {
        "task": "read",
        "source": {"url": "https://en.wikipedia.org/wiki/Test"},
        "window": {"start": 62773, "end": 67814, "index": 6},
    }

    def respond(request):
        if request.url.path == "/tokenize":
            return httpx.Response(200, json={"count": 100, "max_model_len": 32768})
        assert json.loads(request.content)["max_tokens"] == 8192
        return httpx.Response(
            200,
            json={
                "id": "fixture-call",
                "usage": {"completion_tokens": 42},
                "choices": [{"finish_reason": finish, "message": {"content": content}}],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        args = dict(
            runtime_lock=lock,
            task="material_review",
            request=payload,
            response_schema={},
            diagnostics=diagnostics,
        )
        if error:
            with pytest.raises(SemanticServiceError, match=error):
                request_semantics(client, **args)
        else:
            assert request_semantics(client, **args) == {"ok": True}
    assert lock == before
    assert len(diagnostics) == (2 if finish == "length" else 1)
    assert all(
        entry
        == {
            "task": "material_review",
            "request": payload,
            "input_tokens": 100,
            "max_tokens": 8192,
            "finish_reason": finish,
            "usage": {"completion_tokens": 42},
            "candidate": content,
            "request_id": "fixture-call",
        }
        for entry in diagnostics
    )


def test_episode_and_review_requests_share_worker_limit(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from contextvars import copy_context
    from threading import Barrier, BoundedSemaphore, Lock
    import runtime.infra.semantic_service as service

    barrier, lock = Barrier(2), Lock()
    active = maximum = 0

    def once(*args, **kwargs):
        nonlocal active, maximum
        with lock:
            active += 1
            maximum = max(maximum, active)
        barrier.wait(timeout=5)
        with lock:
            active -= 1
        return {"ok": True}

    monkeypatch.setattr(service, "_request_semantics_once", once)
    token = service._request_slots.set(BoundedSemaphore(2))
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [
                pool.submit(
                    copy_context().run, service.request_semantics, None, request={}
                )
                for _ in range(4)
            ]
            assert all(f.result() == {"ok": True} for f in futures)
    finally:
        service._request_slots.reset(token)
    assert maximum == 2
