"""隔離測試資料庫的連線設定、預檢與連線池清理。

供 conftest 建立和清理逐案例的 PostgreSQL 資料庫。連線設定可離線檢查；預檢及連線池清理會使用測試資料庫。
"""
from collections.abc import Mapping
import time

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo
import pytest

TEST_POSTGRES_DSN_ENVIRONMENT = "STUDYDY_TEST_POSTGRES_DSN"


class DatabaseDsn(str):
    def __repr__(self) -> str:
        return "<redacted database DSN>"


def dispose_database_engine(dsn: str) -> None:
    """隔離測試重開連線或刪除資料庫前，釋放指定的連線池。"""
    from runtime.storage import database

    resolved = database.resolve_database_dsn(dsn)
    with database._database_engine_lock:
        engine = database._database_engines.pop(resolved, None)
    if engine is not None:
        engine.dispose()


def _test_postgres_dsn_from_environment(
    environment: Mapping[str, str],
) -> DatabaseDsn | None:
    """只接受明確 test control database；錯誤不回顯 DSN。"""

    # libpq 可用 hostaddr／service 或環境覆蓋實際目的地；預設容器也不可繼承。
    if any(environment.get(key) for key in (
        "PGHOST", "PGHOSTADDR", "PGPORT", "PGSERVICE", "PGSERVICEFILE", "PGSYSCONFDIR"
    )):
        raise ValueError("TEST_POSTGRES_DSN_INVALID")
    raw_dsn = environment.get(TEST_POSTGRES_DSN_ENVIRONMENT)
    if raw_dsn is None:
        return None
    if (
        not isinstance(raw_dsn, str)
        or not raw_dsn
        or "\x00" in raw_dsn
    ):
        raise ValueError("TEST_POSTGRES_DSN_INVALID")
    try:
        fields = conninfo_to_dict(raw_dsn)
    except Exception:
        raise ValueError("TEST_POSTGRES_DSN_INVALID") from None
    database_name = fields.get("dbname")
    host = fields.get("host", "")
    if (
        not isinstance(database_name, str)
        or not database_name.startswith("studydy_test")
        or "hostaddr" in fields
        or "service" in fields
        or not isinstance(host, str)
        or "," in host
        or (
            host not in {"", "127.0.0.1", "localhost"}
            and not host.startswith("/")
        )
    ):
        raise ValueError("TEST_POSTGRES_DSN_INVALID")
    production_dsn = environment.get("STUDYDY_DATABASE_DSN")
    if production_dsn:
        try:
            production_fields = conninfo_to_dict(production_dsn)
        except Exception:
            raise ValueError("TEST_POSTGRES_DSN_INVALID") from None
        target_fields = ("host", "hostaddr", "port", "dbname", "user", "service")
        if all(
            fields.get(name) == production_fields.get(name)
            for name in target_fields
        ):
            raise ValueError("TEST_POSTGRES_DSN_INVALID")
    fields.setdefault("connect_timeout", "2")
    return DatabaseDsn(make_conninfo(**fields))


def _wait_for_postgres(dsn: DatabaseDsn) -> None:
    deadline = time.monotonic() + 60
    while True:
        try:
            with psycopg.connect(dsn) as connection:
                version = connection.execute(
                    "SHOW server_version_num"
                ).fetchone()
                if version is None or not 180_000 <= int(version[0]) < 190_000:
                    pytest.fail("DISPOSABLE_POSTGRES_VERSION_MISMATCH", pytrace=False)
                is_superuser = connection.execute(
                    "SELECT rolsuper FROM pg_roles "
                    "WHERE rolname=current_user"
                ).fetchone()
                if is_superuser != (True,):
                    pytest.fail(
                        "DISPOSABLE_POSTGRES_SUPERUSER_REQUIRED",
                        pytrace=False,
                    )
                break
        except psycopg.OperationalError:
            if time.monotonic() >= deadline:
                pytest.fail("DISPOSABLE_POSTGRES_NOT_READY", pytrace=False)
            time.sleep(0.2)
        except psycopg.Error:
            pytest.fail("DISPOSABLE_POSTGRES_SUPERUSER_REQUIRED", pytrace=False)
