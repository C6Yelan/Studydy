"""以隔離 PostgreSQL 驗證 migration 安裝、回滾與現行資料約束。"""

from concurrent.futures import ThreadPoolExecutor
import shutil
from uuid import uuid4

import psycopg
import pytest

from runtime.storage.migrations import (
    MigrationChecksumError,
    MigrationSqlError,
    load_migrations,
    run_migrations,
)


def test_draft_uses_source_collection_and_rejects_retired_artifact_kind(clean_database_dsn):
    from runtime.sources.source_normalization import create_draft
    from runtime.storage.materials import read_material_library

    run_migrations(clean_database_dsn)
    learner_id = uuid4()
    with psycopg.connect(clean_database_dsn) as connection:
        connection.execute(
            'INSERT INTO learners (learner_id,created_at) VALUES (%s,now())', (learner_id,)
        )
    material_id = create_draft(learner_id, 'Synthetic.pdf', 'source-draft', dsn=clean_database_dsn)
    assert create_draft(learner_id, 'Synthetic.pdf', 'source-draft', dsn=clean_database_dsn) == material_id
    item, = read_material_library(learner_id, dsn=clean_database_dsn)
    assert item['source_artifact_id'] is None and item['source_count'] == 0
    with psycopg.connect(clean_database_dsn) as connection:
        with pytest.raises(psycopg.errors.CheckViolation, match='artifact_role_media'):
            with connection.transaction():
                connection.execute(
                    """INSERT INTO artifacts (
                           artifact_id,learner_id,material_id,kind,media_type,sha256,size_bytes,created_at
                       ) VALUES (%s,%s,%s,'source_pdf','application/pdf',%s,1,now())""",
                    (uuid4(), learner_id, material_id, bytes(32)),
                )


@pytest.mark.parametrize(
    'tamper, reason',
    [
        (
            "UPDATE schema_migrations SET sql_sha256 = repeat('0', 64) WHERE version = 1",
            'MIGRATION_CHECKSUM_DRIFT',
        ),
        (
            'DELETE FROM schema_migrations WHERE version = 2',
            'MIGRATION_LEDGER_SEQUENCE_INVALID',
        ),
        (
            "INSERT INTO schema_migrations VALUES (9999, repeat('0', 64), now())",
            'MIGRATION_VERSION_UNKNOWN',
        ),
    ],
)
def test_damaged_or_old_ledger_is_rejected(clean_database_dsn, tamper, reason):
    run_migrations(clean_database_dsn)
    with psycopg.connect(clean_database_dsn) as connection:
        connection.execute(tamper)
        before = connection.execute(
            'SELECT * FROM schema_migrations ORDER BY version'
        ).fetchall()
    with pytest.raises(MigrationChecksumError, match=reason):
        run_migrations(clean_database_dsn)
    with psycopg.connect(clean_database_dsn) as connection:
        assert connection.execute(
            'SELECT * FROM schema_migrations ORDER BY version'
        ).fetchall() == before


def test_next_migration_rolls_back_and_can_retry(clean_database_dsn, migrations_dir, tmp_path):
    run_migrations(clean_database_dsn)
    candidate = tmp_path / 'migrations'
    shutil.copytree(migrations_dir, candidate)
    next_number = len(load_migrations()) + 1
    next_version = candidate / f'{next_number:04d}_probe.sql'
    next_version.write_text(
        'CREATE TABLE migration_probe (id integer); '
        'SELECT missing_migration_function();'
    )
    with pytest.raises(MigrationSqlError, match='MIGRATION_SQL_FAILED'):
        run_migrations(clean_database_dsn, migrations_dir=candidate)
    with psycopg.connect(clean_database_dsn) as connection:
        assert connection.execute(
            "SELECT to_regclass('public.migration_probe')"
        ).fetchone() == (None,)
        assert connection.execute(
            'SELECT count(*) FROM schema_migrations'
        ).fetchone() == (len(load_migrations()),)
    next_version.write_text('CREATE TABLE migration_probe (id integer);')
    assert run_migrations(clean_database_dsn, migrations_dir=candidate) == (next_number,)
    assert run_migrations(clean_database_dsn, migrations_dir=candidate) == ()


def test_concurrent_install_applies_each_version_once(clean_database_dsn):
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run_migrations(clean_database_dsn), range(2)))
    assert sorted(results) == [(), tuple(m.version for m in load_migrations())]
    with psycopg.connect(clean_database_dsn) as connection:
        assert dict(connection.execute(
            'SELECT version, sql_sha256 FROM schema_migrations'
        )) == {
            m.version: m.sql_sha256 for m in load_migrations()
        }


def test_material_name_length_constraint_on_fresh_database(clean_database_dsn):
    run_migrations(clean_database_dsn)
    owner = uuid4()
    material = uuid4()
    with psycopg.connect(clean_database_dsn) as connection:
        connection.execute("INSERT INTO learners (learner_id,created_at) VALUES (%s,now())", (owner,))
        connection.execute(
            """INSERT INTO materials (material_id,learner_id,display_name,
               upload_idempotency_key_sha256,upload_request_fingerprint,created_at)
               VALUES (%s,%s,%s,%s,%s,now())""",
            (material, owner, "字" * 40, bytes(32), bytes(32)),
        )
        with pytest.raises(psycopg.errors.CheckViolation, match="materials_display_name_length"):
            with connection.transaction():
                connection.execute("UPDATE materials SET display_name=%s WHERE material_id=%s", ("字" * 41, material))
