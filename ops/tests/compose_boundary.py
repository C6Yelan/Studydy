"""核對本機部署設定；不輸出 Compose secrets，不啟動服務。

主要內容：
- 檢查 `compose.yaml` 的服務網路、連接埠與執行權限。
- 核對本機來源、Cookie 和上傳限制設定。
關係與環境：由 CI 的部署設定驗收執行，需要 Docker Compose 和測試環境變數檔，無需資料庫。
用法：在專案根目錄設定 `STUDYDY_TEST_ENV_FILE`，再執行 `python3 ops/tests/compose_boundary.py`。
流程位置：Compose 檔與測試環境變數 → 產生設定並核對 → 輸出驗收摘要。
"""

import json
import os
import subprocess


def validate(config, *, port):
    services = config["services"]
    expected = {
        "frontend": {"application"},
        "backend": {"application", "database", "models"},
        "vllm": {"models"},
        "podcast-provider": {"models"},
        "postgres": {"database"},
        "research-search": {"application"},
    }
    for name, networks in expected.items():
        service = services[name]
        assert set(service["networks"]) == networks, name
        assert not service.get("privileged"), name
        assert service.get("network_mode") != "host", name
        assert not any(
            "docker.sock" in v.get("source", "") for v in service.get("volumes", [])
        ), name
        if name != "frontend":
            assert not service.get("ports"), name
    ports = services["frontend"]["ports"]
    assert len(ports) == 1
    assert (ports[0]["host_ip"], str(ports[0]["published"]), ports[0]["target"]) == (
        "127.0.0.1",
        str(port),
        8080,
    )
    assert config["networks"]["database"]["internal"] is True
    assert config["networks"]["models"]["internal"] is True
    for name, targets in {
        "backend": {"/opt/studydy/models/unlimited-ocr"},
        "vllm": {"/models/gemma"},
        "podcast-provider": {"/models/podcast", "/voices"},
    }.items():
        readonly = {v["target"] for v in services[name]["volumes"] if v.get("read_only")}
        assert targets <= readonly, name
    backend = services["backend"]["environment"]
    assert backend["STUDYDY_SEMANTIC_BASE_URL"] == "http://vllm:8000"
    assert backend["STUDYDY_PODCAST_PROVIDER_URL"] == "http://podcast-provider:18010"
    assert backend["STUDYDY_PUBLIC_ORIGIN"] == "http://127.0.0.1:4173"
    assert str(backend["STUDYDY_SECURE_COOKIE"]).lower() == "false"
    assert str(backend["STUDYDY_UPLOAD_MAX_BYTES"]) == str(
        services["frontend"]["environment"]["STUDYDY_UPLOAD_MAX_BYTES"]
    )


if __name__ == "__main__":
    # 必須傳明確 env-file；禁止隱含讀取正式 .env。
    env_file = os.environ["STUDYDY_TEST_ENV_FILE"]
    result = subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            env_file,
            "-f",
            "compose.yaml",
            "config",
            "--format",
            "json",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, "Compose configuration invalid (output withheld)"
    validate(
        json.loads(result.stdout),
        port=int(os.environ.get("STUDYDY_TEST_PORT", "4173")),
    )
    print("PASS: local ports, networks, origin, cookie and upload settings")
