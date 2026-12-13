"""Gemma HTTP 邊界的受控回應；保留正式 tokenizer、預算與 JSON 解析流程。

供 runtime.infra.semantic_service 等測試替換外部 HTTP 回應，共用模型資訊、計數與對話回應。
環境：此模組不需資料庫。
"""

import json as json_module
from pathlib import Path
import httpx


def model_transport(monkeypatch, respond):
    def post(client, url, *, json: dict, cancellation_check=None):
        if cancellation_check:
            cancellation_check()
        if url.endswith("/tokenize"):
            value = {"count": 100, "max_model_len": 65536}
        else:
            prompt, payload = json["messages"][-1]["content"].split("\nINPUT:\n", 1)
            schema = json["response_format"]["json_schema"]
            result = respond(
                "/v1/chat/completions",
                {
                    "prompt": prompt,
                    "request": json_module.loads(payload),
                    "schema": schema["schema"],
                    "task": schema["name"],
                },
            )
            value = {
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json_module.dumps(result)},
                    }
                ]
            }
        return httpx.Response(200, json=value, request=httpx.Request("POST", url))

    monkeypatch.setattr("runtime.infra.semantic_service._post", post)


def _lock() -> dict:
    lock = json_module.loads(
        (Path(__file__).parents[2] / "local_ai/runtime-lock.json").read_text()
    )
    # 用較小的合成視窗測試模型請求預算，不用於教材綁定。
    lock["semantic_service"]["max_model_len"] = 32768
    return lock


def _chat(contents, requests, *, count=12000):
    def respond(request):
        if request.url.path == "/tokenize":
            return httpx.Response(200, json={"count": count, "max_model_len": 32768})
        body = json_module.loads(request.content)
        requests.append(body["max_tokens"])
        finish, content = contents[len(requests) - 1]
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": finish, "message": {"content": content}}]
            },
        )

    return httpx.Client(transport=httpx.MockTransport(respond))
