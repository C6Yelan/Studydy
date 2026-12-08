"""從空資料庫初始化後檢查單概念題組的資料庫約束。"""
import shutil

import psycopg
import pytest

from runtime.storage.migrations import DEFAULT_MIGRATIONS_DIR, run_migrations


@pytest.fixture
def migrations_dir(tmp_path):
    previous = tmp_path / 'previous'
    previous.mkdir()
    for path in sorted(DEFAULT_MIGRATIONS_DIR.glob('*.sql'))[:28]:
        shutil.copyfile(path, previous/path.name)
    return previous


def test_empty_upgrade_keeps_single_concept_constraints(clean_database_dsn, migrations_dir):
    run_migrations(clean_database_dsn, migrations_dir=migrations_dir)
    assert run_migrations(clean_database_dsn) == (29, 30, 31, 32, 33)
    assert run_migrations(clean_database_dsn) == ()
    with psycopg.connect(clean_database_dsn) as db:
        assert db.execute("SELECT is_nullable FROM information_schema.columns WHERE table_name='assessment_sets' AND column_name='target_concept_id'").fetchone() == ('NO',)
        assert db.execute("SELECT conkey,confkey FROM pg_constraint WHERE conname='assessment_set_items_set_id_study_session_id_knowledge_str_fkey'").fetchone() == ([1,3,4,5],[1,4,5,6])
