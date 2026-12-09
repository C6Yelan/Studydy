"""以產品使用的設定與載入器驗收模型執行環境。

主要內容：
- verify_local_runtime 核對環境與服務身分，再試載入本機 OCR。
- main 將驗收結果輸出為 JSON，並用程序結束碼表示成功或失敗。
關係：維運人員執行此入口；環境核對交給 material_runtime，OCR 載入及鎖由 pdf_evidence 提供。
用法：python -m runtime.infra.local_runtime verify。
流程位置：部署設定 → 核對已安裝環境與文字模型服務 → 試載入 OCR → 輸出驗收結果。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from typing import Any, Mapping

from pdf_evidence.local_ai_process import LocalAIError, start_ocr_process
from pdf_evidence.material_pipeline import material_analysis_lock

from .local_ai_config import read_local_ai_config_from_environment
from .material_runtime import MaterialRuntimeError, runtime_preflight


def _verify_model_loads(local_config: dict[str, Any]) -> None:
    try:
        ocr = start_ocr_process(local_config)
        ocr.close()
    except LocalAIError:
        raise MaterialRuntimeError("ocr_model", "LOCAL_RUNTIME_SMOKE_FAILED") from None


def verify_local_runtime(local_config: dict[str, Any]) -> dict[str, Any]:
    """以產品載入器驗證執行環境與模型能力。"""

    runtime_preflight(local_config)
    # 和教材分析共用同一把鎖，避免驗收與處理工作同時載入 OCR。
    with material_analysis_lock(Path(local_config["private_runtime_root"])):
        _verify_model_loads(local_config)
    return {
        "status": "succeeded",
        "command": "verify",
    }


def _failure(error: Exception) -> dict[str, Any]:
    component = getattr(error, "component", None)
    reason = getattr(error, "reason", None) or getattr(error, "reason_code", None)
    return {
        "status": "failed",
        "command": "verify",
        "component": component if component is not None else "layout",
        "reason": (reason if reason is not None else "LOCAL_RUNTIME_SETTINGS_MISMATCH"),
    }


def main(
    argv: list[str] | None = None,
    environment: Mapping[str, str] | None = None,
) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    try:
        if arguments != ["verify"]:
            raise MaterialRuntimeError("layout", "LOCAL_RUNTIME_SETTINGS_MISMATCH")
        local_config = read_local_ai_config_from_environment(
            os.environ if environment is None else environment
        )
        print(json.dumps(verify_local_runtime(local_config), sort_keys=True))
        return 0
    except Exception as error:
        print(json.dumps(_failure(error), sort_keys=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
