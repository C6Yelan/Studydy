"""核對固定知識結構與工作版本，解析來源及 PDF 定位。

主要內容：
- 核對工作與來源集合、轉檔設定、檔案資料列及教材頁碼的對應。
- 將來源綁定寫入知識地圖，供發布與指定版本讀取時核對。
- 發布時逐一開啟來源檔，核對實際檔案內容。
關係：materials/material_processing.py 解析輸入並定稿；materials/knowledge_publication.py 與 storage/knowledge_structures.py 核對來源綁定。
流程位置：source_revisions.py 封存來源 → 核對來源綁定（本模組）→ 分析、發布及指定版本讀取。
修改時要注意：教材頁碼依 source_revisions.py 與 pdf_evidence/source_set.py 共用的選頁規則重建。
"""

from copy import deepcopy
from uuid import UUID

from sqlalchemy import select

from content_identity import canonical_sha256
from pdf_evidence.analysis_scope import selected_pages
from knowledge_map.structure import finalize_knowledge_structure

from ..storage.tables import (
    Artifact,
    MaterialProcessingRun,
    MaterialSourceSet,
    MaterialSourceSetItem,
    MaterialSource,
    SourceNormalization,
)
from ..storage.database import database_session
from ..storage.artifacts import open_verified_artifact
from ..errors import SourceError
from ..infra.material_runtime import lock_matches_binding
from .source_transcript import transcript_metadata


def _verify_members(session, owner, run, members, items):
    # 先批次取得轉檔工作、來源和檔案資料列，再按封存順序逐筆核對。
    jobs = {
        row.normalization_id: row
        for row in session.scalars(
            select(SourceNormalization).where(
                SourceNormalization.normalization_id.in_(
                    [member.normalization_id for member in members]
                ),
            )
        )
    }
    sources = {
        row.source_id: row
        for row in session.scalars(
            select(MaterialSource).where(
                MaterialSource.source_id.in_([member.source_id for member in members]),
            )
        )
    }
    artifact_ids = {
        UUID(item[f"{prefix}_artifact_id"])
        for item in items
        for prefix in ("original", "normalized", "mapping")
    }
    artifacts = {
        row.artifact_id: row
        for row in session.scalars(
            select(Artifact).where(
                Artifact.artifact_id.in_(artifact_ids),
            )
        )
    }
    for ordinal, (member, item) in enumerate(zip(members, items), 1):
        if (
            member.ordinal != ordinal
            or str(member.source_id) != item["source_id"]
            or str(member.normalization_id) != item["normalization_id"]
        ):
            raise SourceError("SOURCE_BINDING_INVALID")
        job = jobs.get(member.normalization_id)
        source = sources.get(member.source_id)
        if (
            job is None
            or job.status != "ready"
            or job.learner_id != owner
            or job.material_id != run.material_id
            or job.source_id != member.source_id
            or canonical_sha256(job.policy) != item["policy_sha256"]
            or job.page_count != item["page_count"]
            or str(job.normalized_artifact_id) != item["normalized_artifact_id"]
            or str(job.mapping_artifact_id) != item["mapping_artifact_id"]
            or source is None
            or job.analysis_scope != item["analysis_scope"]
            or (source.analysis_scope is None) != (job.analysis_scope is None)
            or (
                job.analysis_scope is not None
                and {k: v for k, v in job.analysis_scope.items() if k != "pages"}
                != source.analysis_scope
            )
        ):
            raise SourceError("SOURCE_BINDING_INVALID")
        for prefix in ("original", "normalized", "mapping"):
            artifact = artifacts.get(UUID(item[f"{prefix}_artifact_id"]))
            if (
                artifact is None
                or artifact.learner_id != owner
                or artifact.material_id != run.material_id
                or bytes(artifact.sha256).hex() != item[f"{prefix}_sha256"]
            ):
                raise SourceError("SOURCE_BINDING_INVALID")
        # 舊來源集合沒有此欄位，保留其原封存身分；新集合核對實際 mapping。
        if "transcript" in item and item["transcript"] != transcript_metadata(
            owner, item, session
        ):
            raise SourceError("SOURCE_BINDING_INVALID")


def _bound_input(session, owner, run):
    """在同一交易核對來源關係，媒體成員有封存逐字稿資料時才開啟其對照檔。"""
    if run is None or run.learner_id != owner:
        raise SourceError("RESOURCE_NOT_FOUND")
    if run.input_source_set_id is None:
        raise SourceError("SOURCE_BINDING_INVALID")
    source_set = session.get(MaterialSourceSet, run.input_source_set_id)
    if (
        source_set is None
        or source_set.learner_id != owner
        or source_set.material_id != run.material_id
    ):
        raise SourceError("SOURCE_BINDING_INVALID")

    manifest = deepcopy(source_set.manifest)
    bundle = deepcopy(run.bundle_manifest)
    members = session.scalars(
        select(MaterialSourceSetItem)
        .where(
            MaterialSourceSetItem.source_set_id == source_set.source_set_id,
        )
        .order_by(MaterialSourceSetItem.ordinal)
    ).all()
    # 用已保存的摘要比對分析工作和來源集合是否相符。
    if (
        bundle.get("source_set_digest") != source_set.digest
        or len(members) != len(manifest["items"])
        or not members
        or bundle.get("schema") != "bundle-manifest/v2"
    ):
        raise SourceError("SOURCE_BINDING_INVALID")

    _verify_members(session, owner, run, members, manifest["items"])

    first_source = manifest["items"][0]
    if str(run.source_artifact_id) != first_source["normalized_artifact_id"]:
        raise SourceError("SOURCE_BINDING_INVALID")
    if bundle.get(
        "processing_policy"
    ) != "source-boundary-incremental/v1" or bundle.get("source_names") != [
        item["original_name"] for item in manifest["items"]
    ]:
        raise SourceError("SOURCE_BINDING_INVALID")
    expected_pages = []
    for item in manifest["items"]:
        for number in selected_pages(item):
            expected_pages.append(
                {
                    "page": len(expected_pages) + 1,
                    "source_id": item["source_id"],
                    "normalized_page": number,
                }
            )
    if bundle["pages"] != expected_pages:
        raise SourceError("SOURCE_BINDING_INVALID")
    return {
        "schema": "structure-input-binding/v2",
        "source_set_id": str(source_set.source_set_id),
        "source_set_digest": source_set.digest,
        "bundle_manifest_sha256": run.bundle_manifest_sha256,
        "manifest": manifest,
        "bundle": bundle,
        "base_revision": run.base_revision,
    }


def _input(owner, run_id, *, dsn=None):
    with database_session(dsn) as session:
        return _bound_input(session, owner, session.get(MaterialProcessingRun, run_id))


def verify_source_files(session, owner, binding):
    """發布邊界檢查完整來源檔案；下載／預覽另由開檔入口檢查實際 bytes。"""
    for item in binding["manifest"]["items"]:
        for prefix in ("original", "normalized", "mapping"):
            with open_verified_artifact(
                owner, UUID(item[f"{prefix}_artifact_id"]), session=session
            ) as blob:
                if blob.sha256 != item[f"{prefix}_sha256"]:
                    raise SourceError("SOURCE_BINDING_INVALID")


def bind_structure_input(owner, run_id, document, *, dsn=None):
    binding = _input(owner, run_id, dsn=dsn)
    return finalize_knowledge_structure(document, binding)


def verify_structure_input(session, run, document):
    expected = _bound_input(session, run.learner_id, run)
    runtime = run.runtime_binding
    if (
        document.get("input_binding") != expected
        or not lock_matches_binding(run.runtime_lock_document, runtime)
        or any(
            runtime[key] != document["provenance"][key]
            for key in ("model_id", "model_revision", "runtime_lock_sha256")
        )
    ):
        raise SourceError("SOURCE_BINDING_INVALID")
    return expected
