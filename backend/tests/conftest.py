"""提供 backend/tests 共用的 pytest 資料庫 fixture。

主要內容：
- 挑選已設定的測試 PostgreSQL 或啟動容器，檢查連線權限。
- 逐案例建立獨立資料庫並清理連線池與資料庫。
環境：只有要求資料庫 fixture 的案例才啟動；需 PostgreSQL 或可啟動 PostgreSQL 的 Docker。
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
import pytest

from backend.tests.database_test_support import (
    DatabaseDsn,
    _test_postgres_dsn_from_environment,
    _wait_for_postgres,
    dispose_database_engine,
)
from runtime.storage.migrations import DEFAULT_MIGRATIONS_DIR


pytestmark = pytest.mark.integration

POSTGRES_IMAGE = (
    "postgres:18.6-bookworm@"
    "sha256:bbf83594798e144bff365a9c191c5d779f181fb3135902064ab8ff11918020fc"
)


def _run_docker(*arguments: str) -> str:
    try:
        completed = subprocess.run(
            ["docker", *arguments],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError:
        pytest.fail("DISPOSABLE_POSTGRES_DOCKER_UNAVAILABLE", pytrace=False)
    if completed.returncode != 0:
        pytest.fail("DISPOSABLE_POSTGRES_DOCKER_FAILED", pytrace=False)
    return completed.stdout.strip()


@pytest.fixture(scope="session")
def migrations_dir() -> Path:
    return DEFAULT_MIGRATIONS_DIR


@pytest.fixture(scope="session")
def postgres_dsn() -> DatabaseDsn:
    try:
        external_dsn = _test_postgres_dsn_from_environment(os.environ)
    except ValueError:
        pytest.fail("TEST_POSTGRES_DSN_INVALID", pytrace=False)
    if external_dsn is not None:
        _wait_for_postgres(external_dsn)
        yield external_dsn
        return

    container_name = f"studydy-postgres-test-{uuid4().hex}"

    _run_docker(
        "run",
        "--detach",
        "--rm",
        "--name",
        container_name,
        "--publish",
        "127.0.0.1::5432",
        "--tmpfs",
        (
            "/var/lib/postgresql:rw,noexec,nosuid,nodev,size=1g,"
            "mode=0700,uid=999,gid=999"
        ),
        "--shm-size",
        "256m",
        "--env",
        "POSTGRES_HOST_AUTH_METHOD=trust",
        "--env",
        "POSTGRES_DB=studydy_test",
        "--env",
        "POSTGRES_USER=studydy_test_owner",
        "--env",
        "PGDATA=/var/lib/postgresql/18/docker",
        "--env",
        (
            "POSTGRES_INITDB_ARGS=--auth-host=trust "
            "--data-checksums --encoding=UTF8 --locale=C"
        ),
        POSTGRES_IMAGE,
    )
    try:
        port_output = _run_docker("port", container_name, "5432/tcp")
        port = port_output.rsplit(":", 1)[-1]
        dsn = DatabaseDsn(
            "host=127.0.0.1 "
            f"port={port} "
            "dbname=studydy_test user=studydy_test_owner "
            "connect_timeout=2"
        )

        _wait_for_postgres(dsn)
        yield dsn
    finally:
        _run_docker("rm", "--force", container_name)


@pytest.fixture
def clean_database_dsn(postgres_dsn: str):
    """每個 test 取得新建、空白且只屬於本次 session container 的 database。"""

    database_name = f"studydy_case_{uuid4().hex}"
    connection_fields = conninfo_to_dict(postgres_dsn)
    with psycopg.connect(postgres_dsn, autocommit=True) as connection:
        connection.execute(
            sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name))
        )
    connection_fields["dbname"] = database_name
    case_dsn = DatabaseDsn(make_conninfo(**connection_fields))
    try:
        with psycopg.connect(case_dsn) as connection:
            assert connection.execute(
                "SELECT count(*) FROM pg_catalog.pg_tables WHERE schemaname='public'"
            ).fetchone() == (0,)
        yield case_dsn
    finally:
        dispose_database_engine(case_dsn)
        with psycopg.connect(postgres_dsn, autocommit=True) as connection:
            connection.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname=%s AND pid<>pg_backend_pid()",
                (database_name,),
            )
            connection.execute(
                sql.SQL("DROP DATABASE {}").format(sql.Identifier(database_name))
            )
