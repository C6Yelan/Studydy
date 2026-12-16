"""組裝並啟動 Studydy 後端 API。

主要內容：
- create_local_app 將執行環境、公開網址、Cookie 及上傳設定交給 API 工廠。
- run_local_app 讀取部署設定並啟動 Uvicorn。
關係：container_app 呼叫啟動函式；依賴 local_ai_config 與 runtime.api.app。
用法：設定部署環境變數後，可用 python -m runtime.infra.local_app 啟動。
流程位置：部署環境變數 → API 設定與應用組裝 → Uvicorn 接收請求。
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
import os
from typing import Any

from fastapi import FastAPI
import uvicorn

from ..api.app import ApiSettings, create_app
from .local_ai_config import read_local_ai_config_from_environment
from document_normalization.converter import MAX_FILE_BYTES


_APP_ENVIRONMENT_KEYS = {
    "profile": "STUDYDY_PROFILE",
    "public_origin": "STUDYDY_PUBLIC_ORIGIN",
    "secure_cookie": "STUDYDY_SECURE_COOKIE",
}


def _required_environment_value(environment: Mapping[str, str], name: str) -> str:
    value = environment.get(name)
    if not isinstance(value, str) or not value or "\x00" in value:
        raise ValueError("LOCAL_APP_SETTINGS_INVALID")
    return value


def _app_arguments_from_environment(environment: Mapping[str, str]) -> dict[str, Any]:
    """讀取列明的部署設定；資料庫連線由 storage 解析。"""

    values = {
        name: _required_environment_value(environment, environment_name)
        for name, environment_name in _APP_ENVIRONMENT_KEYS.items()
    }
    local_config = read_local_ai_config_from_environment(environment)
    profile = values["profile"]
    if profile not in {"local", "test"}:
        raise ValueError("LOCAL_APP_SETTINGS_INVALID")
    if values["secure_cookie"] not in {"true", "false"}:
        raise ValueError("LOCAL_APP_SETTINGS_INVALID")
    return {
        "profile": profile,
        "public_origin": values["public_origin"],
        "secure_cookie": values["secure_cookie"] == "true",
        "local_config": local_config,
        "dsn": None,
        "demo_login_email": environment.get("STUDYDY_DEMO_LOGIN_EMAIL"),
        "demo_login_password": environment.get("STUDYDY_DEMO_LOGIN_PASSWORD"),
        "upload_max_bytes": int(
            environment.get("STUDYDY_UPLOAD_MAX_BYTES", str(MAX_FILE_BYTES))
        ),
    }


def create_local_app(
    *,
    profile: str,
    public_origin: str,
    secure_cookie: bool,
    local_config: dict[str, Any],
    dsn: str | None,
    upload_max_bytes: int = MAX_FILE_BYTES,
    demo_login_email: str | None = None,
    demo_login_password: str | None = None,
) -> FastAPI:
    """驗證設定後建立產品 API；AI 可用性由實際操作檢查。"""

    settings = ApiSettings(
        profile=profile,
        public_origin=public_origin,
        secure_cookie=secure_cookie,
        local_config=deepcopy(local_config),
        dsn=dsn,
        upload_max_bytes=upload_max_bytes,
        demo_login_email=demo_login_email,
        demo_login_password=demo_login_password,
    )
    return create_app(settings)


def run_local_app(
    *,
    environment: Mapping[str, str] | None = None,
    host: str = "127.0.0.1",
    port: int = 8001,
) -> None:
    """以同一組 API/worker 組裝結果啟動正式 Uvicorn server。"""

    app_arguments = _app_arguments_from_environment(
        os.environ if environment is None else environment
    )
    uvicorn.run(
        create_local_app(**app_arguments),
        host=host,
        port=port,
        log_config=None,
        access_log=False,
    )


def main() -> None:
    run_local_app()


if __name__ == "__main__":
    main()
