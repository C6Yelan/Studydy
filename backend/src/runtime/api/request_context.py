"""各功能路由共用的請求、session 與冪等鍵邊界。

- 檢查允許的查詢參數、空請求內容及冪等鍵。
- 從 session cookie 解析使用者身分，分類未登入及儲存失敗。
關係：各功能路由會呼叫本模組，session 解析交給 runtime/accounts/learner_session.py。
流程位置：HTTP 請求 → 輸入與身分核對 → 各功能服務。
修改時要注意：冪等鍵的 UTF-8 長度需與服務層相容，HTTP 入口也會拒絕控制字元。
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID
from fastapi import Request
from ..accounts.learner_session import SessionError, TrustedLearner, resolve_session

if TYPE_CHECKING:
    from .app import ApiSettings

SESSION_COOKIE = "studydy_session"


class ApiFailure(Exception):
    def __init__(self, reason_code: str) -> None:
        super().__init__("API_REQUEST_FAILED")
        self.reason_code = reason_code


def require_query(request: Request, allowed: set[str]) -> None:
    # 同名欄位可能有多個值，保留完整欄位清單才能拒絕這類請求。
    names = [key for key, _ in request.query_params.multi_items()]
    if set(names) - allowed or len(names) != len(set(names)):
        raise ApiFailure("REQUEST_INVALID")


def idempotency_key(request: Request) -> str:
    # 每次請求只接受一個鍵，長度以服務層產生檢查碼時使用的 UTF-8 位元組為準。
    values = request.headers.getlist("idempotency-key")
    if len(values) != 1:
        raise ApiFailure("REQUEST_INVALID")
    value = values[0]
    try:
        encoded = value.encode("utf-8")
    except UnicodeError:
        raise ApiFailure("REQUEST_INVALID") from None
    if not 1 <= len(encoded) <= 256 or any(
        ord(character) < 32 or ord(character) == 127 for character in value
    ):
        raise ApiFailure("REQUEST_INVALID")
    return value


def trusted_learner(request: Request, settings: ApiSettings) -> TrustedLearner:
    # session 儲存失敗時回報服務不可用，讓用戶端與需要重新登入的情形分開處理。
    try:
        learner = resolve_session(request.cookies.get(SESSION_COOKIE), dsn=settings.dsn)
    except SessionError:
        raise ApiFailure("STORAGE_UNAVAILABLE") from None
    if learner is None:
        raise ApiFailure("SESSION_REQUIRED")
    return learner


def owner_id(request: Request, settings: ApiSettings) -> UUID:
    require_query(request, set())
    return trusted_learner(request, settings).learner_id


async def require_empty_body(request: Request) -> None:
    if await request.body() != b"":
        raise ApiFailure("REQUEST_INVALID")
