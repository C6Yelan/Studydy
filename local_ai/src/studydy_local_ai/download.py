"""在 OCR 容器內下載固定 snapshot，不載入模型，也不覆寫未知的模型目錄。"""

# 主要內容：
# - 從 runtime lock 讀取 OCR 模型版本，核對目標目錄的版本標記。
# - 取得固定版本的模型檔，供離線辨識載入。
# 關係：由 Compose 的 OCR 模型安裝工作執行，與辨識子程序共用權重目錄。
# 流程位置：runtime lock → 模型下載（本腳本）→ 本機權重目錄 → OCR 子程序。
# 用法：python -m studydy_local_ai.download --lock <鎖檔> --output <權重目錄>。

import argparse
import json
from pathlib import Path
import re


def download_ocr(root: Path, revision: str) -> None:
    from huggingface_hub import snapshot_download

    marker = root / ".studydy-revision"
    if re.fullmatch(r"[0-9a-f]{40}", revision) is None:
        raise ValueError("OCR_REVISION_INVALID")
    root.mkdir(parents=True, exist_ok=True)
    if (
        root.is_symlink()
        or marker.is_symlink()
        or (marker.exists() and marker.read_text() != revision)
    ):
        raise ValueError("OCR_TARGET_NOT_EMPTY")
    if not marker.exists():
        if any(root.iterdir()):
            raise ValueError("OCR_TARGET_NOT_EMPTY")
        # 先標記版本，下載中斷後才可用同一版本接續，避免把不同版本混在同一目錄。
        marker.write_text(revision)
    snapshot_download(
        "baidu/Unlimited-OCR",
        revision=revision,
        local_dir=root,
        ignore_patterns=["*.pdf"],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lock", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        lock = json.loads(args.lock.read_text())
        download_ocr(args.output, lock["ocr"]["revision"])
    except Exception:
        print(
            "OCR_DOWNLOAD_FAILED: check target directory, model revision and network",
            flush=True,
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
