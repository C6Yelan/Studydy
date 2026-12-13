"""集中定義知識地圖的身分、文字與排序規則。

- 計算概念、關係與文件身分。
- 共用關係排序、合併及先備順序。
- 推導建構結果的狀態，並標記需要來源複核的文件。
關係：草稿建構、驗證、教材審查及概念合併共用本檔。
流程位置：建構或修改知識地圖 → 按同一套規則計算並驗證結果。
修改時要注意：_id、_revision、排序及概念身分規則決定已保存的 ID 與 revision。_revision 排除 run_id、produced_at、metrics，讓同樣內容能跨工作維持相同身分。
"""

from __future__ import annotations

import re
from heapq import heapify, heappop, heappush
from typing import Any

from content_identity import canonical_sha256


STRUCTURE_SCHEMA = "knowledge-structure/v1"
# 此處的順序也是關係的排序優先序。
RELATION_BASIS = {
    "prerequisite": "dependency",
    "part_of": "composition",
    "application": "usage",
    "example": "instantiation",
    "contrast": "comparison",
}
RELATION_TYPES = set(RELATION_BASIS)
RELATION_PRIORITY = {name: index for index, name in enumerate(RELATION_BASIS)}
MAX_CONCEPT_NAME_LENGTH = 256
MAX_RELATION_REASON_LENGTH = 1024
MAX_CLAIM_TEXT_LENGTH = 4096
# 模型臨時 key 最長 64 字，以英數開頭，後續可有底線、句點與連字號。
_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
# 括號、指數、指派等符號是程式或公式的線索，頁眉頁尾辨識會用到。
_CODE_OR_FORMULA = re.compile(r"[;{}]|\[[^\]]*\]|\([^\n()]*\)|\^|(?<![<>=!])=(?!=)")
# 這些理由只表示兩個概念有關，無法解釋關係本身。
_GENERIC_REASONS = {
    "有關",
    "內容相似",
    "同一主題",
    "一起出現",
    "related",
    "similar topic",
}


def _id(kind: str, value: Any) -> str:
    return f"{kind}:sha256:{canonical_sha256(value)}"


def structure_status(
    *,
    concepts,
    excluded_pages,
    rejected_claims,
    literal_repairs,
    rejected_relations,
    source_review_required,
):
    # 有原因便標為 needs_review。沒有概念時是 failed／reject，有概念且有原因時是 partial／review。
    reasons = []
    if excluded_pages:
        reasons.append("PAGES_EXCLUDED")
    if rejected_claims:
        reasons.append("CLAIMS_REJECTED")
    if literal_repairs:
        reasons.append("LITERALS_RESTORED_FROM_SOURCE")
    if rejected_relations:
        reasons.append("RELATIONS_REJECTED")
    if source_review_required:
        reasons.append("SOURCE_REVIEW_SUGGESTED")
    if not concepts:
        reasons.append("NO_CANONICAL_CONCEPT")
    return {
        "processing": (
            "partial"
            if reasons and concepts
            else ("failed" if not concepts else "succeeded")
        ),
        "quality": "needs_review" if reasons else "accepted",
        "decision": "reject" if not concepts else ("review" if reasons else "retain"),
        "reason_codes": reasons,
    }


def mark_source_review_required(document):
    document["source_review_required"] = True
    reasons = document["status"]["reason_codes"]
    if "SOURCE_REVIEW_SUGGESTED" not in reasons:
        reasons.append("SOURCE_REVIEW_SUGGESTED")
    document["status"].update(
        processing="partial", quality="needs_review", decision="review"
    )


def concept_order_key(concept, evidence_order):
    return (
        min(evidence_order[reference] for reference in concept["evidence_refs"]),
        concept["concept_id"],
    )


def concept_identity_id(label, aliases, claim_ids, evidence_refs):
    return _id(
        "concept",
        {
            "label": label,
            "aliases": aliases,
            "claim_ids": claim_ids,
            "evidence_refs": evidence_refs,
        },
    )


def relation_order_key(relation):
    return (
        RELATION_PRIORITY[relation["type"]],
        relation["source_concept_id"],
        relation["target_concept_id"],
        relation["relation_id"],
    )


def primary_section_concept_ids(concepts, section_id):
    return [
        concept["concept_id"]
        for concept in concepts
        if concept["section_ids"][0] == section_id
    ]


def claim_evidence_refs(source_spans):
    return list(dict.fromkeys(span["evidence_id"] for span in source_spans))


def _text(value: Any, *, maximum: int = MAX_CLAIM_TEXT_LENGTH) -> str:
    if not isinstance(value, str):
        raise ValueError("SEMANTIC_OUTPUT_INVALID")
    cleaned = " ".join(value.split())
    if not cleaned or len(cleaned) > maximum or "\x00" in cleaned:
        raise ValueError("SEMANTIC_OUTPUT_INVALID")
    return cleaned


def _cycle(graph: dict[str, set[str]], candidate: tuple[str, str]) -> bool:
    # 從新邊的目標往下做深度優先搜尋。能走回來源，就表示加上這條邊會形成環。
    pending = [candidate[1]]
    visited: set[str] = set()
    while pending:
        node = pending.pop()
        if node == candidate[0]:
            return True
        if node not in visited:
            visited.add(node)
            pending.extend(graph.get(node, ()))
    return False


def _coalesce_relations(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """合併呼叫端持有的候選關係，保留全部支持；有方向衝突則拒絕。"""
    relations = {}
    for row in rows:
        key = (
            frozenset((row["source_concept_id"], row["target_concept_id"])),
            row["type"],
        )
        if key not in relations:
            relations[key] = row
            continue
        other = relations[key]
        # 只有對比關係是對稱的。其他同類關係若把兩端對調，視為方向衝突。
        if (
            row["type"] != "contrast"
            and row["source_concept_id"] != other["source_concept_id"]
        ):
            raise ValueError("RELATION_DIRECTION_CONFLICT")
        other["evidence_refs"] = list(
            dict.fromkeys(other["evidence_refs"] + row["evidence_refs"])
        )
        other["context_refs"] = list(
            dict.fromkeys(other["context_refs"] + row["context_refs"])
        )
        # 合併時保留較低的信心分數。不同的理由以全形分號串接。
        other["confidence"] = min(other["confidence"], row["confidence"])
        if row["learner_reason"] != other["learner_reason"]:
            other["learner_reason"] += "；" + row["learner_reason"]
    result = list(relations.values())
    for row in result:
        row["relation_id"] = _id(
            "relation", {k: v for k, v in row.items() if k != "relation_id"}
        )
    result.sort(key=relation_order_key)
    return result


def _path(
    concepts: list[dict[str, Any]], relations: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    baseline = {concept["concept_id"]: index for index, concept in enumerate(concepts)}
    outgoing = {concept_id: set() for concept_id in baseline}
    incoming = {concept_id: set() for concept_id in baseline}
    for relation in relations:
        if relation["type"] == "prerequisite":
            source, target = (
                relation["source_concept_id"],
                relation["target_concept_id"],
            )
            outgoing[source].add(target)
            incoming[target].add(source)
    prerequisites = {target for target, sources in incoming.items() if sources}
    # 用 Kahn 拓撲排序。當下沒有前置項目的候選，優先選文件中排得較前的概念。
    ready_ids = {key for key, values in incoming.items() if not values}
    ready = [(baseline[key], key) for key in ready_ids]
    heapify(ready)
    completed = set()
    ordered: list[str] = []
    while ready:
        _, source = heappop(ready)
        ready_ids.remove(source)
        ordered.append(source)
        completed.add(source)
        for target in sorted(outgoing[source], key=baseline.get):
            incoming[target].discard(source)
            if (
                not incoming[target]
                and target not in completed
                and target not in ready_ids
            ):
                ready_ids.add(target)
                heappush(ready, (baseline[target], target))
    # 若仍有概念排不進路徑，代表先備關係成環。已有前置概念的步驟標為 prerequisite，其餘為 document_order。
    if len(ordered) != len(concepts):
        raise ValueError("PREREQUISITE_CYCLE")
    return [
        {
            "position": index,
            "concept_id": concept_id,
            "reason": "prerequisite"
            if concept_id in prerequisites
            else "document_order",
        }
        for index, concept_id in enumerate(ordered, start=1)
    ]


def _revision(document: dict[str, Any]) -> str:
    # 除了 revision 自身，也略過執行編號、產出時間及用量，讓同樣的地圖內容重跑後仍有相同身分。
    identity = {
        key: value
        for key, value in document.items()
        if key not in {"revision", "run_id", "produced_at", "metrics"}
    }
    return _id("knowledge-structure", identity)
