"""確認 Podcast 的帳號與教材歸屬，依操作選擇是否鎖教材。

主要內容：
- 從目前帳號的 Podcast 找出所屬教材，拒絕無法存取的教材或節目。
- 依呼叫用途走唯讀或鎖定路徑，只有呼叫端明確允許時才接受已刪除的節目。
關係：podcasts、podcast_progress、podcast_scenes、podcast_videos 共用；voice 透過 podcasts 取用。鎖定路徑使用 storage.materials.require_material。
流程位置：帳號及節目 ID → 核對教材與節目 → 讀取、變更或發布結果。
"""

from sqlalchemy import select

from ..errors import PodcastError
from ..storage.materials import require_material
from ..storage.tables import Material, Podcast


def _locked(db, owner, identity, *, allow_deleted=False, read=False):
    # 先用帳號和節目 ID 找教材，再依操作處理教材鎖；單知道節目 ID 不能存取。
    material_id = db.scalar(
        select(Podcast.material_id).where(
            Podcast.podcast_id == identity, Podcast.learner_id == owner
        )
    )
    if material_id is None:
        raise PodcastError("RESOURCE_NOT_FOUND")
    if read:
        # 固定 revision 的唯讀驗證可能耗時；不持有教材鎖阻擋生成結果保存。
        material = db.scalar(
            select(Material).where(
                Material.material_id == material_id,
                Material.learner_id == owner,
                Material.discard_requested_at.is_(None),
            )
        )
        if material is None:
            raise PodcastError("RESOURCE_NOT_FOUND")
    else:
        material = require_material(db, owner, material_id)
    row = db.get(Podcast, identity, populate_existing=True)
    if row is None or (row.status == "deleted" and not allow_deleted):
        raise PodcastError("RESOURCE_NOT_FOUND")
    return row, material
