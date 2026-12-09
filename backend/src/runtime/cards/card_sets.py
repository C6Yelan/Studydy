"""保存卡組的選材，並從固定版本的知識地圖讀取概念與重點。

主要內容：
- 建立、編輯及刪除卡組，保留重送請求所需的資訊。
- 查詢生成進度，讓失敗的卡組接著生成。
- 組裝卡組摘要、導覽與指定版本的閱讀批次。
關係：卡組由 api/card_routes.py 操作，card_reviews 共用擁有者核對，export_cards 共用分批閱讀，來源由 storage 提供。
流程位置：選取教材版本與概念 → 保存卡組與生成狀態 → 分批供翻卡與匯出讀取。
修改時要注意：materials/version_moves.py 也用 discard_card_contents 清除卡組內容，改清除欄位時須核對承接流程。
"""

from ..storage.materials import (
    require_material,
    validate_concept_selection,
    MaterialLibraryError,
)

from copy import deepcopy
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select

from content_identity import canonical_sha256
from ..storage.artifacts import _key_digest
from ..storage.card_moves import moved_to
from ..storage.knowledge_structures import (
    _prune_unreferenced_structures,
    _read_verified_document,
)
from ..storage.tables import CardSet, Material
from ..storage.database import database_session
from ..storage import card_sources, knowledge_reads
from . import card_generation
from ..infra import model_calls


class CardSetError(MaterialLibraryError):
    pass


def _summary(row, material, moved_to=None):
    return {
        "card_set_id": row.card_set_id,
        "material_id": row.material_id,
        "material_name": material.display_name,
        "knowledge_structure_revision": row.knowledge_structure_revision,
        "name": row.name,
        "card_count": row.card_count,
        "generation": card_generation.progress(row),
        "version": row.version,
        "created_at": row.created_at,
        "is_current_revision": row.knowledge_structure_revision
        == material.head_revision,
        # 學生已把這個舊版卡組移到新版時，指向仍存在的新版卡組。
        "moved_to_card_set_id": moved_to,
    }


def create_card_set(owner, material_id, revision, name, concept_ids, key, *, dsn=None):
    name = validate_concept_selection(name, concept_ids)
    digest = _key_digest(key)
    fingerprint = bytes.fromhex(
        canonical_sha256(
            {
                "revision": revision,
                "name": name,
                "concept_ids": concept_ids,
            }
        )
    )
    with database_session(dsn) as session:
        # 與發布／prune／教材刪除使用同一父資料鎖，避免選材讀完後來源被清理。
        material = require_material(session, owner, material_id)
        existing = session.scalar(
            select(CardSet).where(
                CardSet.learner_id == owner,
                CardSet.material_id == material_id,
                CardSet.idempotency_key_sha256 == digest,
            )
        )
        if existing:
            if bytes(existing.request_fingerprint) != fingerprint:
                raise CardSetError("IDEMPOTENCY_CONFLICT")
            if existing.deleted_at is not None:
                raise CardSetError("RESOURCE_NOT_FOUND")
            return _summary(existing, material)
        document = _read_verified_document(
            session, owner, material_id, revision=revision
        )
        known = {concept["concept_id"] for concept in document["concepts"]}
        if not set(concept_ids) <= known:
            raise CardSetError("REQUEST_INVALID")
        knowledge_reads.prepare_concept_index(
            session, owner, material_id, revision, document=document
        )
        row = CardSet(
            card_set_id=uuid4(),
            learner_id=owner,
            material_id=material_id,
            knowledge_structure_revision=revision,
            name=name,
            concept_ids=list(concept_ids),
            idempotency_key_sha256=digest,
            request_fingerprint=fingerprint,
            created_at=datetime.now(UTC),
            deleted_at=None,
            version=1,
            status="pending",
            generation=card_generation.initial(),
        )
        session.add(row)
        session.flush()
        return _summary(row, material)


def list_card_sets(owner, *, dsn=None):
    with database_session(dsn) as session:
        rows = session.execute(
            select(CardSet, Material)
            .join(
                Material,
                (Material.material_id == CardSet.material_id)
                & (Material.learner_id == CardSet.learner_id),
            )
            .where(
                CardSet.learner_id == owner,
                CardSet.deleted_at.is_(None),
                Material.discard_requested_at.is_(None),
            )
            .order_by(CardSet.created_at.desc(), CardSet.card_set_id)
        ).all()
        targets = moved_to(session, owner, [row[0].card_set_id for row in rows])
        return {
            "schema": "card-set-list/v1",
            "card_sets": [
                _summary(*row, targets.get(row[0].card_set_id)) for row in rows
            ],
        }


def _owned_card(session, owner, card_set_id, *, read=False, allow_deleted=False):
    """先鎖教材再讀卡組；刪除收據只有刪除入口可重播。"""
    material_id = session.scalar(
        select(CardSet.material_id).where(
            CardSet.learner_id == owner,
            CardSet.card_set_id == card_set_id,
        )
    )
    if material_id is None:
        raise CardSetError("RESOURCE_NOT_FOUND")
    material = require_material(session, owner, material_id, read=read)
    row = session.get(CardSet, card_set_id)
    if row is None or (not allow_deleted and row.deleted_at is not None):
        raise CardSetError("RESOURCE_NOT_FOUND")
    return row, material


def update_card_set(
    owner, card_set_id, name, expected_version, concept_ids=None, *, dsn=None
):
    with database_session(dsn) as session:
        row, material = _owned_card(session, owner, card_set_id)
        material_id = material.material_id
        selection = row.concept_ids if concept_ids is None else concept_ids
        name = validate_concept_selection(name, selection)
        document = _read_verified_document(
            session,
            owner,
            material_id,
            revision=row.knowledge_structure_revision,
        )
        known = {concept["concept_id"] for concept in document["concepts"]}
        if not set(selection) <= known:
            raise CardSetError("REQUEST_INVALID")
        # 保存已確認的選取順序，讓學習路徑推薦不被教材原始排列覆蓋。
        ordered = list(selection)
        unchanged = row.name == name and row.concept_ids == ordered
        # 回應遺失後可重送相同結果；其他舊版本編輯必須重新讀取。
        if row.version != expected_version:
            if row.version == expected_version + 1 and unchanged:
                return _summary(row, material)
            raise CardSetError("CARD_SET_CONFLICT")
        if not unchanged:
            if row.concept_ids != ordered:
                # 仍被選取的概念只沿用設計政策與模型身分都相符的卡面。
                # 撤銷舊工作租約，由新一輪生成重算頁數。
                row.card_count = None
                row.page_counts = {}
                results = {
                    identity: item
                    for identity, item in row.generation.get("results", {}).items()
                    if identity in ordered
                }
                row.generation = card_generation.initial(
                    results, previous=row.generation
                )
                row.status = "pending"
                row.lease_token = None
                row.lease_expires_at = None
            row.name = name
            row.concept_ids = ordered
            row.version += 1
            session.flush()
        return _summary(row, material)


def discard_card_contents(row):
    """釋放卡面與結構，保留建立請求的最小重送收據。"""
    row.deleted_at = datetime.now(UTC)
    # 刪除時結束未完成的生成，收據不留在 pending／running。
    if row.status in ("pending", "running"):
        row.status = "failed"
    row.knowledge_structure_revision = None
    row.name = ""
    row.concept_ids = []
    row.card_count = None
    row.page_counts = {}
    row.generation = {}
    row.lease_token = None
    row.lease_expires_at = None


def delete_card_set(owner, card_set_id, *, dsn=None):
    with database_session(dsn) as session:
        row, material = _owned_card(session, owner, card_set_id, allow_deleted=True)
        material_id = material.material_id
        if row.deleted_at is None:
            from ..learning.learning_retention import preserve_learning
            preserve_learning(session, owner, "cards", card_set_id)
            # 留下最小重送收據，舊建立請求不能在刪除後復活卡組；同時釋放版本引用。
            discard_card_contents(row)
            session.flush()
            _prune_unreferenced_structures(
                session, owner, material_id, material.head_revision
            )
    model_calls.discard("cards", card_set_id, owner)
    return {"schema": "card-set-deleted/v1", "card_set_id": card_set_id}


def generation_status(owner, card_set_id, *, retry=False, dsn=None):
    restarted = False
    with database_session(dsn) as session:
        row, _ = _owned_card(session, owner, card_set_id, read=not retry)
        if retry and row.status == "failed":
            state = deepcopy(row.generation)
            # 舊流程可能停在尚未略過的核對失敗概念，重試時照現行規則處理該概念。
            if state.get("error_code") == "CARD_DESIGN_REVIEW_FAILED":
                card_generation.skip_rejected(state, row.concept_ids)
            row.generation = {**state, "error_code": None, "luna_attempt": str(uuid4())}
            row.status = "pending"
            restarted = True
        result = card_generation.progress(row)
    if restarted:
        model_calls.discard("cards", card_set_id, owner)
    return result


def read_card_study(owner, card_set_id, *, offset=0, expected_version=None, dsn=None):
    with database_session(dsn) as session:
        row, material = _owned_card(session, owner, card_set_id)
        material_id = material.material_id
        if expected_version is not None and (
            row.version != expected_version or row.status != "ready"
        ):
            raise CardSetError("CARD_SET_CONFLICT")
        if not 0 <= offset < len(row.concept_ids) or offset % 8:
            raise CardSetError("REQUEST_INVALID")
        meta = knowledge_reads.source_metadata(
            session, owner, material_id, row.knowledge_structure_revision
        )
        if expected_version is not None:
            return card_sources.batch(session, row, meta, offset, 8)
        target = moved_to(session, owner, [row.card_set_id]).get(row.card_set_id)
        return {
            "schema": "card-study/v1",
            **_summary(row, material, target),
            "source_resolver": meta["source_resolver"],
            "status": meta["status"],
            "navigation": card_sources.navigation(row, meta),
            "batch": card_sources.batch(session, row, meta, 0, 8)
            if row.status == "ready"
            else None,
        }
