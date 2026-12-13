"""依序套用資料庫 migration，核對已完成版本的 SQL 檢查碼。

- 載入連續版本的 SQL，驗證初始化基準及已套用的帳本。
- 以跨程序鎖序列化升級，每版 SQL 與帳本在同一交易完成。
關係：部署啟動時透過 database.py 連線，使用 baseline.py 核對初始化身分。
流程位置：部署啟動 → 核對基準與帳本 → 逐版套用尚未完成的 SQL。
修改時要注意：已套用 SQL 的 SHA-256 記在帳本，交件版另以 0001 的檢查碼核對初始化身分。
新增結構變更時須另加 migration，保留既有檔案內容。
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re
from typing import Any

import psycopg
from psycopg import Connection

from .database import connect_database
from .baseline import (
    BaselineError,
    read_marker,
    record_fresh,
    verify_marker,
)

DEFAULT_MIGRATIONS_DIR = Path(__file__).resolve().parents[3] / "migrations"
MIGRATION_FILENAME = re.compile(r"^(?P<version>[0-9]{4})_[a-z0-9_]+\.sql$")
MIGRATION_LOCK_KEY = 7_879_485_451_541_603_879


class MigrationError(RuntimeError):
    """Migration 無法安全完成。"""


class MigrationChecksumError(MigrationError):
    """已套用 SQL 與目前檔案不一致。"""


class MigrationLockError(MigrationError):
    """無法取得或正確釋放 migration lock。"""


class MigrationSqlError(MigrationError):
    """SQL 執行失敗，該版本的 transaction 已回滾。"""


@dataclass(frozen=True)
class Migration:
    version: int
    sql: str
    sql_sha256: str


def load_migrations(
    migrations_dir: Path = DEFAULT_MIGRATIONS_DIR,
) -> tuple[Migration, ...]:
    """載入連續且命名明確的 migration，拒絕模糊順序。"""

    try:
        sql_paths = sorted(migrations_dir.glob("*.sql"))
    except OSError:
        raise MigrationError("MIGRATION_FILES_UNAVAILABLE") from None
    if not sql_paths:
        raise MigrationError("MIGRATION_FILES_MISSING")

    migrations: list[Migration] = []
    for path in sql_paths:
        match = MIGRATION_FILENAME.fullmatch(path.name)
        if match is None:
            raise MigrationError("MIGRATION_FILENAME_INVALID")
        try:
            sql = path.read_text(encoding="utf-8")
        except OSError:
            raise MigrationError("MIGRATION_FILE_UNREADABLE") from None
        if not sql.strip():
            raise MigrationError("MIGRATION_SQL_EMPTY")
        migrations.append(
            Migration(
                version=int(match.group("version")),
                sql=sql,
                sql_sha256=sha256(sql.encode("utf-8")).hexdigest(),
            )
        )

    versions = [migration.version for migration in migrations]
    if versions != list(range(1, len(migrations) + 1)):
        raise MigrationError("MIGRATION_VERSION_SEQUENCE_INVALID")
    return tuple(migrations)


def _read_applied_migrations(connection: Connection[Any]) -> dict[int, str]:
    table_name = connection.execute(
        "SELECT to_regclass(%s)", ("public.schema_migrations",)
    ).fetchone()
    if table_name is None or table_name[0] is None:
        return {}
    rows = connection.execute(
        "SELECT version, sql_sha256 FROM schema_migrations ORDER BY version"
    ).fetchall()
    return {version: checksum for version, checksum in rows}


def _verify_applied_migrations(
    migrations: tuple[Migration, ...],
    applied: dict[int, str],
) -> None:
    expected = {migration.version: migration.sql_sha256 for migration in migrations}
    if set(applied) - set(expected):
        raise MigrationChecksumError("MIGRATION_VERSION_UNKNOWN")
    if sorted(applied) != list(range(1, len(applied) + 1)):
        raise MigrationChecksumError("MIGRATION_LEDGER_SEQUENCE_INVALID")
    for version, checksum in applied.items():
        if expected[version] != checksum:
            raise MigrationChecksumError("MIGRATION_CHECKSUM_DRIFT")


def run_migrations(
    dsn: str | None = None,
    *,
    migrations_dir: Path = DEFAULT_MIGRATIONS_DIR,
) -> tuple[int, ...]:
    """依序執行尚未套用的版本，每版 schema 與 ledger 同進退。"""

    migrations = load_migrations(migrations_dir)
    applied_now: list[int] = []
    connection = connect_database(dsn, autocommit=True)
    lock_acquired = False
    try:
        try:
            # 升級橫跨多個交易，用連線層的鎖讓另一個程序等到整批結束。
            connection.execute("SELECT pg_advisory_lock(%s)", (MIGRATION_LOCK_KEY,))
            lock_acquired = True
        except psycopg.Error:
            raise MigrationLockError("MIGRATION_LOCK_FAILED") from None

        try:
            applied = _read_applied_migrations(connection)
        except psycopg.Error:
            raise MigrationSqlError("MIGRATION_LEDGER_READ_FAILED") from None
        marker = read_marker(connection)
        if marker is not None:
            verify_marker(marker, migrations[0].sql_sha256)
        elif applied:
            _verify_applied_migrations(migrations, applied)
            raise BaselineError("BASELINE_MARKER_MISSING")
        elif connection.execute(
            "SELECT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public')"
        ).fetchone()[0]:
            raise BaselineError("MIGRATION_DATABASE_NOT_EMPTY")
        _verify_applied_migrations(migrations, applied)

        for migration in migrations:
            if migration.version in applied:
                continue
            try:
                with connection.transaction():
                    connection.execute(migration.sql)
                    if migration.version == 1:
                        # 首版的基準標記與帳本一起提交，中斷後才能依同一基準接續。
                        record_fresh(connection, migration.sql_sha256)
                    connection.execute(
                        """
                        INSERT INTO schema_migrations (
                            version, sql_sha256, applied_at
                        ) VALUES (%s, %s, statement_timestamp())
                        """,
                        (migration.version, migration.sql_sha256),
                    )
            except psycopg.Error:
                raise MigrationSqlError("MIGRATION_SQL_FAILED") from None
            applied_now.append(migration.version)
    finally:
        try:
            if lock_acquired:
                connection.execute(
                    "SELECT pg_advisory_unlock(%s)", (MIGRATION_LOCK_KEY,)
                )
        except psycopg.Error:
            pass
        finally:
            try:
                connection.close()
            except Exception:
                pass
    return tuple(applied_now)
