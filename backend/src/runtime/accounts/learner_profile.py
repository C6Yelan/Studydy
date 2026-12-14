"""個人顯示名稱：只存學生自己設定的名稱，未設定時維持 NULL。

- 讀取目前帳號的顯示名稱，提供給個人檔案頁。
- 更新前整理 Unicode 字元和空白，接受清除名稱。
關係：由 api/app.py 的個人檔案路由傳入已確認的帳號身分，讀寫 learners.display_name。
流程位置：個人檔案請求 → 讀取名稱或正規化後寫入 → 回傳已保存的名稱。
修改時要注意：名稱長度同時受資料庫的 learners_display_name_check 和前端的 response-validation.ts 約束。
"""

from __future__ import annotations

import unicodedata
from uuid import UUID

from .learner_session import SessionError
from ..storage.database import database_session
from ..storage.tables import Learner

DISPLAY_NAME_MAX = 20


def normalize_display_name(value: str | None) -> str | None:
    """NFC 正規化並去除前後空白；空字串視為清除名稱。"""
    if value is None:
        return None
    name = unicodedata.normalize("NFC", value).strip()
    if not name:
        return None
    # 字數按實際保存的名稱計算，避免首尾空白或同一字的分解形式影響判斷。
    if len(name) > DISPLAY_NAME_MAX or any(
        unicodedata.category(char) in {"Cc", "Zl", "Zp"} for char in name
    ):
        raise SessionError("REQUEST_INVALID")
    return name


def _view(learner: Learner) -> dict:
    return {"schema": "learner-profile/v1", "display_name": learner.display_name}


def read_profile(owner: UUID, *, dsn=None) -> dict:
    with database_session(dsn) as db:
        learner = db.get(Learner, owner)
        if learner is None:
            raise SessionError("SESSION_REQUIRED")
        return _view(learner)


def update_profile(owner: UUID, display_name: str | None, *, dsn=None) -> dict:
    name = normalize_display_name(display_name)
    with database_session(dsn) as db:
        learner = db.get(Learner, owner, with_for_update=True)
        if learner is None:
            raise SessionError("SESSION_REQUIRED")
        learner.display_name = name
        db.flush()
        return _view(learner)
