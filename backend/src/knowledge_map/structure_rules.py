"""Knowledge Structure 的 ID、字面值與關係排序規則。"""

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
_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_TECHNICAL = re.compile(
    r"\\(?:[0abfnrtv\\'\"?]|x[0-9A-Fa-f]+|u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8})"
    r"|'[^'\n]{0,80}'|\"[^\"\n]{0,80}\"|(?:==|!=|<=|>=|->|::|&&|\|\||<<|>>)"
    r"|[+\-*/%<>&|!~]"
    r"|(?<!\w)[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:\s?(?:%|[A-Za-zµμ°][A-Za-z0-9µμ°/^.-]{0,15}))?"
)
_CODE_OR_FORMULA = re.compile(r"[;{}]|\[[^\]]*\]|\([^\n()]*\)|\^|(?<![<>=!])=(?!=)")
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
    identity = {
        key: value
        for key, value in document.items()
        if key not in {"revision", "run_id", "produced_at", "metrics"}
    }
    return _id("knowledge-structure", identity)
