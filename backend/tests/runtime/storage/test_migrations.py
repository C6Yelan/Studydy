"""以隔離 PostgreSQL 驗證 migration 安裝、回滾與現行資料約束。

對象：runtime.storage.migrations 的交件版安裝與升級，以及 migration 所建立的資料庫約束。
"""

from concurrent.futures import ThreadPoolExecutor
import shutil

import psycopg
import pytest

from runtime.storage import baseline
from runtime.storage.migrations import (
    MigrationChecksumError,
    MigrationSqlError,
    load_migrations,
    run_migrations,
)


pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    "tamper, reason",
    [
        (
            "UPDATE schema_migrations SET sql_sha256 = repeat('0', 64) WHERE version = 1",
            "MIGRATION_CHECKSUM_DRIFT",
        ),
        (
            "DELETE FROM schema_migrations WHERE version = 1",
            "MIGRATION_LEDGER_SEQUENCE_INVALID",
        ),
        (
            "INSERT INTO schema_migrations VALUES (9999, repeat('0', 64), now())",
            "MIGRATION_VERSION_UNKNOWN",
        ),
    ],
)
def test_damaged_or_old_ledger_is_rejected(
    clean_database_dsn, migrations_dir, tmp_path, tamper, reason
):
    candidate = tmp_path / "migrations"
    shutil.copytree(migrations_dir, candidate)
    next_number = len(load_migrations()) + 1
    (candidate / f"{next_number:04d}_probe.sql").write_text("SELECT 1;")
    run_migrations(clean_database_dsn, migrations_dir=candidate)
    with psycopg.connect(clean_database_dsn) as connection:
        connection.execute(tamper)
        before = connection.execute(
            "SELECT * FROM schema_migrations ORDER BY version"
        ).fetchall()
    with pytest.raises(MigrationChecksumError, match=reason):
        run_migrations(clean_database_dsn, migrations_dir=candidate)
    with psycopg.connect(clean_database_dsn) as connection:
        assert (
            connection.execute(
                "SELECT * FROM schema_migrations ORDER BY version"
            ).fetchall()
            == before
        )


def test_next_migration_rolls_back_and_can_retry(
    clean_database_dsn, migrations_dir, tmp_path
):
    candidate = tmp_path / "migrations"
    shutil.copytree(migrations_dir, candidate)
    next_number = len(load_migrations()) + 1
    next_version = candidate / f"{next_number:04d}_probe.sql"
    next_version.write_text(
        "CREATE TABLE migration_probe (id integer); "
        "SELECT missing_migration_function();"
    )
    with pytest.raises(MigrationSqlError, match="MIGRATION_SQL_FAILED"):
        run_migrations(clean_database_dsn, migrations_dir=candidate)
    with psycopg.connect(clean_database_dsn) as connection:
        assert baseline.read_marker(connection)[2] == "fresh"
        assert connection.execute(
            "SELECT to_regclass('public.migration_probe')"
        ).fetchone() == (None,)
        assert connection.execute(
            "SELECT count(*) FROM schema_migrations"
        ).fetchone() == (len(load_migrations()),)
    next_version.write_text("CREATE TABLE migration_probe (id integer);")
    assert run_migrations(clean_database_dsn, migrations_dir=candidate) == (
        next_number,
    )
    assert run_migrations(clean_database_dsn, migrations_dir=candidate) == ()


def test_concurrent_install_applies_each_version_once(clean_database_dsn):
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run_migrations(clean_database_dsn), range(2)))
    assert sorted(results) == [(), tuple(m.version for m in load_migrations())]
    with psycopg.connect(clean_database_dsn) as connection:
        assert dict(
            connection.execute("SELECT version, sql_sha256 FROM schema_migrations")
        ) == {m.version: m.sql_sha256 for m in load_migrations()}
        assert baseline.read_marker(connection)[:3] == (
            "studydy-school-0001",
            load_migrations()[0].sql_sha256,
            "fresh",
        )
