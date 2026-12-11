"""受控模型走一次全量重分析；正式教材與真實模型不在測試範圍。

對象：runtime.materials.maintenance_reanalysis 從既有來源建置新版、保存筆記並發布的流程。
環境：需隔離 PostgreSQL。
"""

import pytest
from sqlalchemy import delete

from backend.tests.product_fixtures import closed_loop
from backend.tests.source_revision_test_support import revisions
from backend.tests.maintenance_test_support import maintained
from runtime.materials import maintenance_reanalysis as maintenance
from runtime.sources.source_revisions import retry_revision, SourceError
from runtime.storage.database import database_session
from runtime.storage.knowledge_structures import (
    read_knowledge_structure,
    _prune_unreferenced_structures,
)
from runtime.storage.tables import (
    MaterialProcessingRun,
    Material,
    MaterialNotes,
    KnowledgeChapters,
)


pytestmark = pytest.mark.integration


def test_full_reanalysis_keeps_old_version_and_has_one_budget(maintained):
    owner, material, settings, dsn, execute, original, sent = maintained
    run_id = maintenance.enqueue(settings, dsn=dsn)
    assert maintenance.enqueue(settings, dsn=dsn) == run_id
    completed = execute()
    assert completed.status == "succeeded", completed.error_code
    assert any("sections" in request for request in sent)
    assert any("concepts" in request for request in sent)
    document = read_knowledge_structure(
        owner.learner_id, material, run_id=run_id, dsn=dsn
    ).document
    assert document["revision"] != original["revision"]
    assert document["source_set_sha256"] == original["source_set_sha256"]
    assert len(document["concepts"]) == len(original["concepts"])
    assert maintenance.enqueue(settings, dsn=dsn) == run_id  # head已換也不建立第二次。
    with database_session(dsn) as session:
        _prune_unreferenced_structures(
            session, owner.learner_id, material, document["revision"]
        )
    assert (
        read_knowledge_structure(
            owner.learner_id, material, revision=original["revision"], dsn=dsn
        ).document
        == original
    )
    report = maintenance.status(dsn=dsn)
    assert report["budget"]["reserved_calls"] == len(sent)
    assert report["chapters"] == report["summary"] == "pending"


def test_maintenance_run_may_publish_a_replaced_source_set(revisions, maintained):
    # 一次性維護腳本可替換來源後全量重分析；來源綁定仍由該 run 自己的 source set 驗證。
    owner, material, settings, dsn, execute, original, sent = maintained
    add, start = revisions[4], revisions[5]
    replacement = add("B.pdf", "A queue removes the earliest inserted element first.")
    run_id = start([replacement], "replaced-sources", original["revision"]).run_id
    with database_session(dsn) as session:
        session.get(MaterialProcessingRun, run_id).maintenance = {
            "mode": "demo-full-reanalysis/v1",
            "limit": 2000,
            "reserved_calls": 0,
        }
    completed = execute()
    assert completed.status == "succeeded", completed.error_code
    document = read_knowledge_structure(
        owner.learner_id, material, run_id=run_id, dsn=dsn
    ).document
    assert document["source_set_sha256"] != original["source_set_sha256"]
    with database_session(dsn) as session:
        assert session.get(Material, material).head_revision == document["revision"]
        assert (
            session.get(MaterialProcessingRun, run_id).maintenance["reserved_calls"]
            == len(sent)
            > 0
        )


def test_exhaustion_preserves_head_and_cannot_reset_through_retry(maintained):
    owner, material, settings, dsn, execute, original, sent = maintained
    run_id = maintenance.enqueue(settings, dsn=dsn)
    with database_session(dsn) as session:
        row = session.get(MaterialProcessingRun, run_id)
        row.maintenance = {**row.maintenance, "reserved_calls": 300}
    completed = execute()
    assert completed.status == "failed"
    assert completed.error_code == "MATERIAL_MODEL_BUDGET_EXHAUSTED"
    assert sent == []
    with database_session(dsn) as session:
        assert session.get(Material, material).head_revision == original["revision"]
    assert maintenance.enqueue(settings, dsn=dsn) == run_id
    with pytest.raises(SourceError, match="REQUEST_INVALID"):
        retry_revision(
            owner.learner_id, run_id, "cannot-reset-budget", settings, dsn=dsn
        )


@pytest.fixture
def published_maintenance(maintained):
    _, _, settings, dsn, execute, _, _ = maintained
    run_id = maintenance.enqueue(settings, dsn=dsn)
    assert execute().status == "succeeded"
    revision = maintenance.status(dsn=dsn)["revision"]
    # 只執行本次發布的新摘要工作。
    with database_session(dsn) as session:
        session.execute(
            delete(MaterialNotes).where(MaterialNotes.structure_revision != revision)
        )
    return maintained, run_id, revision


@pytest.mark.parametrize("maintained", [2], indirect=True)
def test_automatic_chapters_and_summary_share_actual_call_reservations(
    published_maintenance,
):
    from runtime.materials import knowledge_chapters
    from runtime.notes import material_notes

    maintained, _, revision = published_maintenance
    dsn, sent = maintained[3], maintained[6]
    with database_session(dsn) as session:
        session.execute(
            delete(KnowledgeChapters).where(
                KnowledgeChapters.structure_revision != revision
            )
        )
    before = len(sent)
    assert knowledge_chapters.step(dsn=dsn)
    assert material_notes.step(dsn=dsn)
    report = maintenance.status(dsn=dsn)
    assert report["chapters"] == "ready", report
    assert report["summary"] == "ready", report
    assert len(sent) > before + 1
    assert report["budget"]["reserved_calls"] == len(sent)


def test_completed_summary_manual_regeneration_is_outside_maintenance_budget(
    published_maintenance,
):
    from runtime.notes import material_notes

    maintained, _, revision = published_maintenance
    owner, material, _, dsn, _, _, sent = maintained
    assert material_notes.step(dsn=dsn)
    report = maintenance.status(dsn=dsn)
    assert report["summary"] == "ready", report
    reserved = report["budget"]["reserved_calls"]
    assert reserved == len(sent)
    material_notes.generate(owner.learner_id, material, revision, "summary", 1, dsn=dsn)
    assert material_notes.step(dsn=dsn)
    assert maintenance.status(dsn=dsn)["summary"] == "ready"
    assert len(sent) > reserved
    assert maintenance.status(dsn=dsn)["budget"]["reserved_calls"] == reserved


def test_unpublished_summary_retry_keeps_exhausted_budget(published_maintenance):
    from runtime.notes import material_notes

    maintained, run_id, revision = published_maintenance
    owner, material, _, dsn, _, _, sent = maintained
    with database_session(dsn) as session:
        run = session.get(MaterialProcessingRun, run_id)
        run.maintenance = {**run.maintenance, "reserved_calls": 300}
    before = len(sent)
    assert material_notes.step(dsn=dsn)
    material_notes.generate(owner.learner_id, material, revision, "summary", 0, dsn=dsn)
    assert material_notes.step(dsn=dsn)
    with database_session(dsn) as session:
        row = session.get(
            MaterialNotes, (owner.learner_id, material, revision, "summary")
        )
        assert row.generation == 0 and row.status == "failed"
        assert row.error_code == "MATERIAL_MODEL_BUDGET_EXHAUSTED"
    assert len(sent) == before
    assert maintenance.status(dsn=dsn)["budget"]["reserved_calls"] == 300
