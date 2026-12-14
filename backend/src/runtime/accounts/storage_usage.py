"""帳號空間只計已保存的成品與分析檔。

5 GiB 是接受新工作的門檻。並行工作可能各自通過檢查，完成後的實際用量可超過上限。
"""

from __future__ import annotations

import os
import stat
from uuid import UUID

from sqlalchemy import func, select, text

from ..storage.artifacts import _root
from ..storage.database import database_session
from ..storage.tables import Artifact

# 每個帳號的總空間上限（5 GiB）。
ACCOUNT_STORAGE_LIMIT_BYTES = 5 * 1024 * 1024 * 1024
# 全站還沒有同類成品可平均時的每集預估。
DEFAULT_EPISODE_AUDIO_BYTES = 20 * 1024 * 1024
DEFAULT_EPISODE_VIDEO_BYTES = 64 * 1024 * 1024


class StorageQuotaError(RuntimeError):
    """新增檔案會超過帳號空間；只帶位元組數，不含路徑或內容。"""

    def __init__(self, used_bytes: int, limit_bytes: int) -> None:
        super().__init__("STORAGE_QUOTA_EXCEEDED")
        self.used_bytes = used_bytes
        self.limit_bytes = limit_bytes


def _analysis_usage(path):
    """一次掃描同時累計總量與第一層教材目錄，不跟隨symlink。"""
    amounts = {}
    def scan(directory, material=None):
        try:
            entries = os.scandir(directory)
        except FileNotFoundError:
            return
        with entries:
            for entry in entries:
                try:
                    details = entry.stat(follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if stat.S_ISDIR(details.st_mode):
                    scan(entry.path, material if material is not None else entry.name)
                elif stat.S_ISREG(details.st_mode):
                    amounts[material] = amounts.get(material, 0) + details.st_size
    scan(path)
    return amounts


def episode_estimates(db) -> dict:
    """新工作的每集起始估值：全站既有同類成品的平均大小。"""
    averages = dict(
        db.execute(
            select(Artifact.kind, func.avg(Artifact.size_bytes))
            .where(Artifact.kind.in_(("podcast_audio", "podcast_video")))
            .group_by(Artifact.kind)
        ).all()
    )
    return {
        "audio": max(1, int(averages.get("podcast_audio") or DEFAULT_EPISODE_AUDIO_BYTES)),
        "video": max(1, int(averages.get("podcast_video") or DEFAULT_EPISODE_VIDEO_BYTES)),
    }


def _usage(db, owner: UUID) -> dict:
    rows = db.execute(text("""
        SELECT m.material_id, m.display_name,
               CASE a.kind WHEN 'podcast_audio' THEN 'podcast_audio_bytes'
                           WHEN 'podcast_video' THEN 'podcast_video_bytes'
                           ELSE 'material_files_bytes' END AS category,
               coalesce(sum(a.size_bytes), 0) AS bytes
        FROM materials m LEFT JOIN artifacts a
          ON a.material_id=m.material_id AND a.learner_id=m.learner_id
        WHERE m.learner_id=:owner GROUP BY m.material_id, m.display_name, category
    """), {"owner": owner}).all()
    breakdown = dict.fromkeys(('material_files_bytes', 'podcast_audio_bytes', 'podcast_video_bytes',
                               'analysis_bytes'), 0)
    materials = {}
    for row in rows:
        size = int(row.bytes)
        breakdown[row.category] += size
        item = materials.setdefault(row.material_id.hex, {'material_id':str(row.material_id),
            'display_name':row.display_name, 'used_bytes':0})
        item['used_bytes'] += size
    analysis = _analysis_usage(_root() / 'analysis' / owner.hex)
    breakdown['analysis_bytes'] = sum(analysis.values())
    # 找不到對應教材的分析檔仍占帳號空間，教材排行只列目前找得到的教材。
    for directory, size in analysis.items():
        if directory in materials:
            materials[directory]['used_bytes'] += size
    used = sum(breakdown.values())
    return {
        'schema':'account-storage/v3', 'used_bytes':used,
        'limit_bytes':ACCOUNT_STORAGE_LIMIT_BYTES, 'remaining_bytes':max(0, ACCOUNT_STORAGE_LIMIT_BYTES-used),
        'breakdown':breakdown,
        'largest_materials':sorted((item for item in materials.values() if item['used_bytes']),
                                   key=lambda item:(-item['used_bytes'], item['material_id']))[:5],
    }


def account_usage(owner: UUID, *, dsn=None) -> dict:
    with database_session(dsn) as db:
        return _usage(db, owner)


def require_room(db, owner: UUID, incoming_bytes: int) -> None:
    used = _usage(db, owner)["used_bytes"]
    if used + max(incoming_bytes, 1) > ACCOUNT_STORAGE_LIMIT_BYTES:
        raise StorageQuotaError(used, ACCOUNT_STORAGE_LIMIT_BYTES)
