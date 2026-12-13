"""教材處理取消必須具有刪除教材或取消更新的權限。

對象：runtime.materials.material_processing 隨教材刪除或版本取消終止的工作。
環境：需隔離 PostgreSQL。
"""

from uuid import UUID, uuid4

import pytest

import runtime.materials.material_processing as processing
from backend.tests.product_fixtures import seed_run, closed_loop


pytestmark = pytest.mark.integration


@pytest.fixture
def cancellation_run(closed_loop):
    learner, source, settings, structure, dsn, _token = closed_loop
    run = seed_run(
        learner.learner_id, source.material_id, "cancel-test", settings, dsn=dsn
    )
    return learner, source, settings, structure, dsn, run


def read(fixture):
    learner, _, _, _, dsn, run = fixture
    return processing.read_material_processing_run(
        learner.learner_id, run.run_id, dsn=dsn
    )


@pytest.mark.parametrize("stage", ["pending", "publishing"])
def test_internal_primitive_cannot_create_cancel_only_intent(cancellation_run, stage):
    learner, _, _, _, dsn, run = cancellation_run
    if stage == "publishing":
        processing.claim_next_material_processing_run(dsn=dsn)
        for next_stage in ("evidence", "semantics", "publishing"):
            processing._record_progress(run.run_id, next_stage, 1, 1, dsn=dsn)
    before = read(cancellation_run)
    with pytest.raises(
        processing.MaterialProcessingError, match="MATERIAL_RUN_INVALID"
    ):
        processing.request_material_processing_cancellation(
            learner.learner_id, run.run_id, dsn=dsn
        )
    assert read(cancellation_run) == before and before.cancel_requested_at is None
    if stage == "pending":
        with pytest.raises(
            processing.MaterialProcessingError, match="MATERIAL_RUN_NOT_FOUND"
        ):
            processing.request_material_processing_cancellation(
                uuid4(), run.run_id, dsn=dsn
            )


def test_terminal_primitive_is_unchanged(cancellation_run):
    learner, _, _, original, dsn, run = cancellation_run
    processing.claim_next_material_processing_run(dsn=dsn)
    for stage in ("evidence", "semantics", "publishing"):
        processing._record_progress(run.run_id, stage, 1, 1, dsn=dsn)
    processing._record_failure(run.run_id, "EXPECTED_FAILURE", dsn=dsn)
    failed = read(cancellation_run)
    assert (
        processing.request_material_processing_cancellation(
            learner.learner_id, run.run_id, dsn=dsn
        )
        == failed
    )
    published = processing.read_material_processing_run(
        learner.learner_id, UUID(original["run_id"]), dsn=dsn
    )
    assert (
        processing.request_material_processing_cancellation(
            learner.learner_id, published.run_id, dsn=dsn
        )
        == published
    )


@pytest.mark.parametrize("terminal", ["failed", "cancelled", "interrupted"])
def test_review_progress_persists_through_failure_cancel_and_recovery(
    cancellation_run, terminal
):
    from datetime import UTC, datetime, timedelta
    from runtime.storage.tables import MaterialProcessingRun
    from runtime.storage.database import database_session

    learner, _, _, _, dsn, run = cancellation_run
    processing.claim_next_material_processing_run(dsn=dsn)
    processing._record_progress(run.run_id, "evidence", 368, 368, dsn=dsn)
    processing._record_progress(run.run_id, "semantics", 6442, 6442, dsn=dsn)
    processing._record_progress(run.run_id, "review", 31, 49, dsn=dsn)
    with pytest.raises(
        processing.MaterialProcessingError, match="MATERIAL_RUN_INVALID"
    ):
        processing._record_progress(run.run_id, "publishing", 368, 368, dsn=dsn)
    if terminal == "failed":
        processing._record_failure(run.run_id, "EXPECTED_REVIEW_FAILURE", dsn=dsn)
    else:
        with database_session(dsn) as session:
            row = session.get(MaterialProcessingRun, run.run_id)
            if terminal == "cancelled":
                row.cancel_requested_at = datetime.now(UTC)
            else:
                row.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        assert processing.recover_interrupted_material_runs(dsn=dsn) == 1
    stored = read(cancellation_run)
    if terminal == "interrupted":
        assert stored.status == "pending" and stored.auto_retry_count == 1
        assert stored.auto_retry_reason == "RESTART_INTERRUPTED"
        assert stored.progress_stage == "queued"
        return
    assert stored.status == ("cancelled" if terminal == "cancelled" else "failed")
    assert (stored.progress_stage, stored.completed_units, stored.total_units) == (
        "review",
        31,
        49,
    )
    assert (stored.completed_pages, stored.total_pages) == (368, 368)
