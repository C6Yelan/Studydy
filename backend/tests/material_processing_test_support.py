"""共用的正式處理 run 建置，供測試發布合成教材。"""
from runtime.materials.material_processing import _record_progress, claim_next_material_processing_run


def advance_run_to_publishing(run_id, *, dsn):
    claim = claim_next_material_processing_run(dsn=dsn)
    assert claim is not None and claim.run.run_id == run_id
    for stage in ("evidence", "semantics", "publishing"):
        _record_progress(run_id, stage, 1, 1, dsn=dsn)
