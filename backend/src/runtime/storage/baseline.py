"""新資料庫初始化的識別標記與 migration prefix 驗證。

- 記錄並讀取初始化基準，核對基準名稱及前七份 SQL 的合併摘要。
- 確認中斷後接續安裝時仍使用同一批初始化檔案。
關係：由 migrations.py 在執行升級時呼叫。
流程位置：首次套用 migration → 寫入基準標記 → 下次安裝或啟動時比對。
修改時要注意：帳本保存已套用檔案的 SHA-256，0001–0007 還會納入基準摘要。
"""

from datetime import datetime, UTC

from psycopg.types.json import Jsonb

from content_identity import canonical_sha256

BASELINE_ID = "studydy-schema-20261019"
BASELINE_VERSIONS = 7


class BaselineError(RuntimeError):
    """只回傳固定原因碼；不回顯 SQL、教材或連線設定。"""


def prefix_digest(migrations):
    # 首版安裝時就綁定前七份 SQL，帳本當時只會有已完成的版本。
    if len(migrations) < BASELINE_VERSIONS:
        raise BaselineError("BASELINE_FILES_INCOMPLETE")
    return canonical_sha256(
        {str(m.version): m.sql_sha256 for m in migrations[:BASELINE_VERSIONS]}
    )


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


def verify_marker(marker, migrations):
    if marker[0] != BASELINE_ID or marker[1] != prefix_digest(migrations):
        raise BaselineError("BASELINE_IDENTITY_MISMATCH")


def record_fresh(connection, migrations):
    connection.execute(
        "INSERT INTO schema_baseline VALUES (true,%s,%s,%s,%s,NULL,%s)",
        (BASELINE_ID, prefix_digest(migrations), "fresh", datetime.now(UTC), Jsonb({})),
    )
