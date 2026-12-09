"""驗證來源 PDF 並複製快照，讓後續擷取穩定讀取同一份內容。

- 確認實際開啟的來源是一般檔案，再複製其內容。
- 確認快照能以 PDF 開啟，並取得頁數。
關係：由 source_set.py 與 ocr_recovery.py 呼叫，PDF 檢查使用 PyMuPDF。
流程位置：正規化後的 PDF → 驗證與快照複製 → 頁面擷取或區塊重辨識。
"""

from __future__ import annotations

import os
from pathlib import Path
import stat
from typing import Any

import pymupdf


def snapshot_pdf_source(request: Any, snapshot_path: Path) -> dict[str, Any]:
    """從已開啟的來源檔複製快照，再確認 PDF 頁數。"""

    if not isinstance(request, dict) or set(request) != {
        "media_type",
        "source_path",
        "expected_source_sha256",
    }:
        raise ValueError("SOURCE_READ_FAILED")
    if request["media_type"] != "application/pdf":
        raise ValueError("MEDIA_TYPE_INVALID")
    try:
        source_path = Path(request["source_path"])
    except TypeError:
        raise ValueError("SOURCE_READ_FAILED") from None
    try:
        source_descriptor = os.open(
            source_path,
            os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0),
        )
    except FileNotFoundError:
        raise ValueError("SOURCE_READ_FAILED") from None
    except (OSError, ValueError):
        raise ValueError("SOURCE_READ_FAILED") from None
    snapshot_descriptor: int | None = None
    try:
        # 核對實際開啟的檔案，再用同一個檔案描述符複製內容。
        source_status = os.fstat(source_descriptor)
        if not stat.S_ISREG(source_status.st_mode):
            raise ValueError("SOURCE_READ_FAILED")
        snapshot_descriptor = os.open(
            snapshot_path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600,
        )
        prefix = b""
        with os.fdopen(source_descriptor, "rb") as source:
            source_descriptor = -1
            with os.fdopen(snapshot_descriptor, "wb") as snapshot:
                snapshot_descriptor = None
                while chunk := source.read(1024 * 1024):
                    if len(prefix) < 5:
                        prefix += chunk[: 5 - len(prefix)]
                    snapshot.write(chunk)
        if prefix != b"%PDF-":
            raise ValueError("PDF_INVALID")
    except ValueError:
        raise
    except OSError:
        raise ValueError("SOURCE_READ_FAILED") from None
    finally:
        if source_descriptor >= 0:
            os.close(source_descriptor)
        if snapshot_descriptor is not None:
            os.close(snapshot_descriptor)
    page_count = _snapshot_page_count(snapshot_path)
    return {
        **request,
        "source_path": str(snapshot_path),
        "page_count": page_count,
    }


def _snapshot_page_count(snapshot_path: Path) -> int:
    """檔頭符合後仍須實際開啟快照，確認 PDF 可讀且有頁面。"""
    try:
        document = pymupdf.open(snapshot_path)
    except ValueError:
        raise
    except (OSError, TypeError) as error:
        raise ValueError("SOURCE_READ_FAILED") from error
    except Exception as error:
        raise ValueError("PDF_INVALID") from error
    try:
        if document.needs_pass:
            raise ValueError("PDF_ENCRYPTED")
        page_count = document.page_count
    finally:
        document.close()
    if page_count < 1:
        raise ValueError("PDF_INVALID")
    return page_count
