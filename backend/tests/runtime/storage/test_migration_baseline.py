"""以隔離 PostgreSQL 驗證初始化標記、基準身分與非空資料庫保護。

對象：runtime.storage.migrations 的交件版初始化。
"""

import psycopg
import pytest

from runtime.storage import baseline
from runtime.storage.migrations import run_migrations


pytestmark = pytest.mark.integration


def test_existing_unledgered_database_is_not_initialized(clean_database_dsn):
    with psycopg.connect(clean_database_dsn) as connection:
        connection.execute("CREATE TABLE retained_data(id integer)")
        connection.execute("INSERT INTO retained_data VALUES(42)")
    with pytest.raises(baseline.BaselineError, match="MIGRATION_DATABASE_NOT_EMPTY"):
        run_migrations(clean_database_dsn)
    with psycopg.connect(clean_database_dsn) as connection:
        assert connection.execute("SELECT * FROM retained_data").fetchall() == [(42,)]


@pytest.mark.parametrize(
    "tamper",
    [
        "UPDATE schema_baseline SET baseline_id = 'another-schema'",
        "UPDATE schema_baseline SET prefix_sha256 = repeat('0', 64)",
    ],
)
def test_rejects_different_initial_schema(clean_database_dsn, tamper):
    run_migrations(clean_database_dsn)
    with psycopg.connect(clean_database_dsn) as connection:
        connection.execute(tamper)
    with pytest.raises(baseline.BaselineError, match="BASELINE_IDENTITY_MISMATCH"):
        run_migrations(clean_database_dsn)
