"""內容身分的唯一序列化規則；保留已保存來源、Revision 與請求的 bytes。

主要內容：
- canonical_bytes：鍵排序、無空白、不轉 ASCII 的 JSON bytes，拒絕 NaN／Infinity。
- canonical_sha256：上述 bytes 的 SHA-256，用作來源、知識結構、工作與快取的內容身分。
- evidence_block_id：由頁面、閱讀順序與區塊座標組出 Evidence 區塊 ID。
關係：pdf_evidence、knowledge_map、learning_adaptation 與 runtime 各子套件共用；任何寫進資料庫或封存檔的 hash 都經過這裡。
流程位置：教材擷取 Evidence → 建立區塊 ID → 知識結構與各衍生內容以 canonical_sha256 綁定輸入。
修改時要注意：輸出 bytes 只要改變一個位元，已保存的 ID、revision 與 hash 就全部對不上；不可調整參數或欄位名稱。
"""

import hashlib
import json
from typing import Any


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
        # PDF 字型擷取可能含孤立 surrogate；以 JSON escape 無損保存，既有 UTF-8 hash 不變。
    ).encode("utf-8", errors="backslashreplace")


def canonical_sha256(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def evidence_block_id(page_ref: str, reading_order: int, region: list[float]) -> str:
    return "block:sha256:" + canonical_sha256(
        {"page_ref": page_ref, "reading_order": reading_order, "region": region}
    )
