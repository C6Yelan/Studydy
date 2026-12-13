"""新資料庫初始化的識別標記與交件版基準驗證。

- 記錄並讀取初始化基準，核對基準名稱及 0001 的 SHA-256。
- 確認中斷後接續安裝時仍使用同一份初始化檔案。
關係：由 migrations.py 在執行升級時呼叫。
流程位置：首次套用 migration → 寫入基準標記 → 下次安裝或啟動時比對。
修改時要注意：帳本保存已套用檔案的 SHA-256，新增版本不改變 0001 的基準身分。
"""

from datetime import datetime, UTC

from psycopg.types.json import Jsonb

BASELINE_ID = "studydy-school-0001"


class BaselineError(RuntimeError):
    """只回傳固定原因碼；不回顯 SQL、教材或連線設定。"""


def read_marker(connection):
    if (
        connection.execute("SELECT to_regclass('public.schema_baseline')").fetchone()[0]
        is None
    ):
        return None
    rows = connection.execute(
        "SELECT baseline_id,prefix_sha256,method FROM schema_baseline"
    ).fetchall()
    if len(rows) != 1:
        raise BaselineError("BASELINE_MARKER_INVALID")
    return rows[0]


def verify_marker(marker, initial_sha256):
    if marker[0] != BASELINE_ID or marker[1] != initial_sha256:
        raise BaselineError("BASELINE_IDENTITY_MISMATCH")


def record_fresh(connection, initial_sha256):
    connection.execute(
        "INSERT INTO schema_baseline VALUES (true,%s,%s,%s,%s,NULL,%s)",
        (BASELINE_ID, initial_sha256, "fresh", datetime.now(UTC), Jsonb({})),
    )
