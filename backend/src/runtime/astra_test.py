"""本輪明確啟用的 Astra 替代測試；新工作保存真實 provider 身分。"""

from copy import deepcopy

MODEL = "gpt-6.2-astra"
REVISION = "codex-exec:astra-test/v1"
PROTOCOL = "codex-exec-astra/v1"
SWITCH = "codex-exec-astra"
SERVER = {"package": "codex-exec", "version": "astra-test/v1", "python": "3.12"}


def test_lock(lock):
    result = deepcopy(lock)
    result["semantic_service"].update(
        model_id=MODEL,
        revision=REVISION,
        api_protocol=PROTOCOL,
        max_model_len=65536,
        server=deepcopy(SERVER),
    )
    return result
