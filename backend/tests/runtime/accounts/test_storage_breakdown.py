"""帳號空間的分類、總計與教材排行；隔離資料。

對象：runtime.accounts 的空間統計與來源、產出檔的儲存計量。
環境：需隔離 PostgreSQL 及暫存產物目錄。
"""

from datetime import timedelta
from uuid import uuid4

from backend.tests.product_fixtures import closed_loop
from runtime.accounts import storage_usage
from runtime.sources.source_normalization import create_draft
from runtime.storage.database import database_session
from runtime.storage.artifacts import _root

import pytest


pytestmark = pytest.mark.integration


def test_breakdown_and_top_five_include_only_owner_storage(closed_loop):
    owner, _, _, _, dsn, _ = closed_loop
    materials = [
        create_draft(owner.learner_id, f"教材{i}", f"storage-{i}", dsn=dsn)
        for i in range(1, 7)
    ]
    root = _root() / "analysis" / owner.learner_id.hex
    for index, material in enumerate(materials, 1):
        directory = root / material.hex / "run"
        directory.mkdir(parents=True)
        (directory / "checkpoint.json").write_bytes(b"x" * (index * 100000))
        with database_session(dsn) as db:
            storage_usage.reserve(
                db,
                owner.learner_id,
                material,
                "upload",
                index * 10,
                intent=bytes(32),
                lease=timedelta(days=1),
                writer_id=uuid4(),
            )
    (root / "unassigned").write_bytes(b"x" * 1000)
    foreign = _root() / "analysis" / uuid4().hex
    foreign.mkdir()
    (foreign / "private").write_bytes(b"x" * 99999)
    result = storage_usage.account_usage(owner.learner_id, dsn=dsn)
    assert sum(result["breakdown"].values()) == result["used_bytes"]
    assert result["breakdown"]["analysis_bytes"] == 2101000
    assert result["reserved_bytes"] == result["breakdown"]["reserved_bytes"] == 210
    assert [r["material_id"] for r in result["largest_materials"]] == [
        str(m) for m in reversed(materials[1:])
    ]
    assert [r["used_bytes"] for r in result["largest_materials"]] == [
        i * 100010 for i in range(6, 1, -1)
    ]
