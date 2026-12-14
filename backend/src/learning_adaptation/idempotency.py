"""統一學習與評量服務保存冪等鍵的方式。

主要內容：
- 以 UTF-8 編碼後的長度檢查請求的冪等鍵。
- 計算保存用的 SHA-256，沿用各服務的例外類別與錯誤碼。
關係：由 study_sessions、assessments 及 answer_events 呼叫。
流程位置：建立、操作題組或保存作答的請求 → 計算冪等鍵（本模組） → 查詢或保存請求紀錄。
修改時要注意：既有紀錄已用此結果作為查詢鍵。改算法會讓重送找不到原紀錄。
"""

from hashlib import sha256


def key_digest(value: str, error: type[Exception], reason: str) -> bytes:
    if isinstance(value, str):
        encoded = value.encode()
        if 1 <= len(encoded) <= 256:
            return sha256(encoded).digest()
    raise error(reason)
