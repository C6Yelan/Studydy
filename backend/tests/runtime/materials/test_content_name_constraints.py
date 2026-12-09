"""在現行 schema 驗證卡組名稱限制及刪除收據。"""

import psycopg
import pytest

from product_fixtures import closed_loop
from runtime.cards import card_sets


def test_card_name_length_constraint_and_deleted_receipt(closed_loop):
    owner, source, _, document, dsn, _ = closed_loop
    ids = [concept["concept_id"] for concept in document["concepts"]]
    cards = card_sets.create_card_set(
        owner.learner_id, source.material_id, document["revision"], "字" * 40, ids, "cards", dsn=dsn,
    )
    deleted = card_sets.create_card_set(
        owner.learner_id, source.material_id, document["revision"], "刪除前", ids, "deleted", dsn=dsn,
    )
    card_sets.delete_card_set(owner.learner_id, deleted["card_set_id"], dsn=dsn)

    with psycopg.connect(dsn) as db:
        assert db.execute(
            "SELECT name,knowledge_structure_revision,concept_ids FROM card_sets WHERE card_set_id=%s",
            (deleted["card_set_id"],),
        ).fetchone() == ("", None, [])
        with pytest.raises(psycopg.errors.CheckViolation, match="card_sets_check"):
            with db.transaction():
                db.execute(
                    "UPDATE card_sets SET name=%s WHERE card_set_id=%s",
                    ("字" * 41, cards["card_set_id"]),
                )
