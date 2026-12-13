"""驗證 database_test_support 如何限制測試資料庫連線。

測試情境：
- 遮蔽 DSN 並拒絕錯誤目的地與 libpq 環境設定接管連線。
- 啟動預檢在缺少所需權限時拒絕執行。
環境：不需資料庫，預檢連線使用測試替身。
"""

from __future__ import annotations

from psycopg.conninfo import conninfo_to_dict
import pytest

from backend.tests import database_test_support as fixture_module
from backend.tests.database_test_support import (
    DatabaseDsn,
    _test_postgres_dsn_from_environment,
)


pytestmark = pytest.mark.integration


def test_explicit_test_postgres_dsn_is_redacted_and_keeps_test_database():
    dsn = _test_postgres_dsn_from_environment(
        {
            "STUDYDY_TEST_POSTGRES_DSN": (
                "host=127.0.0.1 dbname=studydy_test_control user=studydy_test_owner"
            )
        }
    )

    assert isinstance(dsn, DatabaseDsn)
    assert repr(dsn) == "<redacted database DSN>"
    assert conninfo_to_dict(dsn)["dbname"] == "studydy_test_control"
    assert conninfo_to_dict(dsn)["connect_timeout"] == "2"


@pytest.mark.parametrize(
    "environment",
    [
        {"STUDYDY_TEST_POSTGRES_DSN": "dbname=studydy_v2"},
        {
            "STUDYDY_TEST_POSTGRES_DSN": (
                "host=database.example dbname=studydy_test_control"
            )
        },
        {
            "STUDYDY_TEST_POSTGRES_DSN": (
                "host=127.0.0.1 dbname=studydy_test_control user=tester"
            ),
            "STUDYDY_DATABASE_DSN": (
                "user=tester dbname=studydy_test_control host=127.0.0.1"
            ),
        },
        {"STUDYDY_TEST_POSTGRES_DSN": "not-a-dsn"},
        {
            "STUDYDY_TEST_POSTGRES_DSN": "host=localhost hostaddr=127.0.0.1 dbname=studydy_test_control"
        },
        {
            "STUDYDY_TEST_POSTGRES_DSN": "host=localhost service=unresolved dbname=studydy_test_control"
        },
        {
            "STUDYDY_TEST_POSTGRES_DSN": "host=/tmp,remote.example dbname=studydy_test_control"
        },
    ],
)
def test_explicit_test_postgres_dsn_rejects_production_or_invalid_targets(
    monkeypatch, environment
):
    monkeypatch.setattr(
        fixture_module.psycopg, "connect", lambda *_: pytest.fail("must not connect")
    )
    with pytest.raises(ValueError, match="TEST_POSTGRES_DSN_INVALID"):
        _test_postgres_dsn_from_environment(environment)


@pytest.mark.parametrize(
    ("explicit_dsn", "variable"),
    [
        (False, "PGHOST"),
        (False, "PGHOSTADDR"),
        (False, "PGPORT"),
        (False, "PGSERVICE"),
        (False, "PGSERVICEFILE"),
        (False, "PGSYSCONFDIR"),
        (True, "PGHOST"),
    ],
)
def test_inherited_libpq_routing_is_rejected_for_external_and_disposable_tests(
    variable, explicit_dsn
):
    environment = {variable: "synthetic-routing-override"}
    if explicit_dsn:
        environment["STUDYDY_TEST_POSTGRES_DSN"] = (
            "host=127.0.0.1 dbname=studydy_test_control"
        )
    with pytest.raises(ValueError, match="TEST_POSTGRES_DSN_INVALID"):
        _test_postgres_dsn_from_environment(environment)


def test_postgres_preflight_requires_superuser_before_database_tests(
    monkeypatch,
):
    class Query:
        def __init__(self, row):
            self._row = row

        def fetchone(self):
            return self._row

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def execute(self, statement):
            if statement == "SHOW server_version_num":
                return Query(("180006",))
            return Query((False,))

    monkeypatch.setattr(fixture_module.psycopg, "connect", lambda _: Connection())

    with pytest.raises(
        pytest.fail.Exception,
        match="DISPOSABLE_POSTGRES_SUPERUSER_REQUIRED",
    ):
        fixture_module._wait_for_postgres(DatabaseDsn("dbname=studydy_test_control"))
