"""驗證 `studydy_local_ai/protocol.py` 的 JSON 解碼與 OCR 請求驗證。

主要內容：
- 拒絕含重複鍵、NaN 或巢狀過深的 JSON。
- 解出合法請求的 PNG 位元組，拒絕帶有額外欄位的影像資料。
關係與環境：由 pytest 以記憶體內的資料執行，無需資料庫、網路或模型。
流程位置：JSON 或 OCR 請求 → 協定驗證 → 解碼結果或協定錯誤。
"""

import base64

import pytest

from studydy_local_ai.protocol import (
    ProtocolError,
    decode_json_object,
    validate_ocr_request,
)


def test_json_contract_rejects_duplicate_nan_and_deep_values():
    for encoded in (
        b'{"x":1,"x":2}',
        b'{"x":NaN}',
        (b'{"x":' * 33) + b'0' + (b'}' * 33),
    ):
        with pytest.raises(ProtocolError):
            decode_json_object(encoded, 10_000)


def test_ocr_request_decodes_only_bound_png():
    png = b"\x89PNG\r\n\x1a\npublic"
    request = {
        "schema": "local-ocr-request/v1",
        "request_id": "page-1",
        "render": {
            "sha256": "1" * 64,
            "width": 100,
            "height": 200,
            "png_base64": base64.b64encode(png).decode("ascii"),
        },
    }
    assert validate_ocr_request(request)["png_bytes"] == png
    request["render"]["extra"] = True
    with pytest.raises(ProtocolError):
        validate_ocr_request(request)
