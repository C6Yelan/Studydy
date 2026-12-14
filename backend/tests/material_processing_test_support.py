"""共用的正式處理 run 建置，供測試發布合成教材。

供教材、來源、學習和 Podcast 測試重用 runtime.materials.material_processing 的領取與進度保存。
流程：待領取工作 → 依階段寫入進度 → 可發布的 run。需隔離 PostgreSQL。
"""

from runtime.materials.material_processing import (
    _record_progress,
    claim_next_material_processing_run,
)


def advance_run_to_publishing(run_id, *, dsn):
    claim = claim_next_material_processing_run(dsn=dsn)
    assert claim is not None and claim.run.run_id == run_id
    for stage in ("evidence", "semantics", "publishing"):
        _record_progress(run_id, stage, 1, 1, dsn=dsn)
