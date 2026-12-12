"""研究期間保留已驗證的 PDF 或網頁正文文字；選取後沿用同一份內容。

主要內容：
- 為待匯入內容建立快照收據，與研究進度一起保存。
- 依研究工作及收據讀回內容，並在提交、取消或刪除的對應路徑清理快照。
關係：research.py 寫入並提供 research_workflow.py 讀回快照的函式；
topics.py 可在未建立教材時取消並清理快照。ops/research/qualify_scope.py 使用收據建構函式。
流程位置：閱讀取得可保存的原文 → 保存快照 → 接續閱讀或將選定來源加入教材。
修改時要注意：快照收據的摘要對應實際保存的內容；網頁原頁摘要另留於來源資訊，
不可拿來取代匯入文字的摘要。大小上限須與 0004_research.sql 的資料庫約束一致。
"""

from copy import deepcopy
from datetime import UTC, datetime
from hashlib import sha256

from sqlalchemy import delete, select

from ..errors import SourceError
from ..storage.tables import ResearchDocument
from ..storage.database import database_session


def snapshot(data, metadata):
    """收據綁定實際匯入 bytes；HTML 的原頁 hash 另留 metadata。"""
    digest = sha256(data).hexdigest()
    pdf = data.startswith(b"%PDF-")
    if (
        not data
        or len(data) > 90 * 1024 * 1024
        or (not pdf and metadata.get("format") != "html")
    ):
        raise SourceError("RESEARCH_FORMAT_UNSUPPORTED")
    if pdf and metadata.get("original_sha256", digest) != digest:
        raise SourceError("RESEARCH_SOURCE_CHANGED")
    metadata = deepcopy(metadata)
    metadata.setdefault("original_sha256", digest)
    metadata["acquired_at"] = (
        metadata.get("acquired_at") or datetime.now(UTC).isoformat()
    )
    return {"sha256": digest, "size_bytes": len(data), "metadata": metadata}


def persist(db, research_id, candidates):
    # 呼叫端已在同一交易鎖定父資料與研究列並核對租約；快照和收據隨進度一起提交。
    for candidate in candidates:
        document = candidate.pop("_acquired_document", None)
        if document is None:
            continue
        data, metadata = document
        receipt = snapshot(data, metadata)
        digest = bytes.fromhex(receipt["sha256"])
        if db.get(ResearchDocument, (research_id, digest)) is None:
            db.add(
                ResearchDocument(
                    research_id=research_id,
                    sha256=digest,
                    size_bytes=len(data),
                    content=data,
                )
            )
        candidate["_document_snapshot"] = receipt


def read(research_id, receipt, expected_sha256, *, dsn=None):
    # 選取目標、收據與研究工作須指向同一快照；大小用資料列已保存的值核對。
    if receipt.get("sha256") != expected_sha256:
        raise SourceError("RESEARCH_SNAPSHOT_UNAVAILABLE")
    try:
        digest = bytes.fromhex(receipt["sha256"])
    except (KeyError, TypeError, ValueError):
        raise SourceError("RESEARCH_SNAPSHOT_UNAVAILABLE") from None
    with database_session(dsn) as db:
        row = db.execute(
            select(ResearchDocument.content, ResearchDocument.size_bytes).where(
                ResearchDocument.research_id == research_id,
                ResearchDocument.sha256 == digest,
            )
        ).one_or_none()
        if row is None:
            raise SourceError("RESEARCH_SNAPSHOT_UNAVAILABLE")
    if row.size_bytes != receipt.get("size_bytes"):
        raise SourceError("RESEARCH_SNAPSHOT_UNAVAILABLE")
    metadata = deepcopy(receipt["metadata"])
    media, suffix = (
        ("text/plain", ".txt")
        if metadata.get("format") == "html"
        else ("application/pdf", ".pdf")
    )
    return bytes(row.content), media, suffix, metadata


def discard(db, research_id, *, keep_sha256=()):
    # 清理研究工作專用的快照列；已匯入的檔案由教材的檔案保存流程管理。
    statement = delete(ResearchDocument).where(
        ResearchDocument.research_id == research_id
    )
    if keep_sha256:
        statement = statement.where(
            ResearchDocument.sha256.not_in(
                [bytes.fromhex(value) for value in keep_sha256]
            )
        )
    db.execute(statement)
