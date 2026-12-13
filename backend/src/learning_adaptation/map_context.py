"""將已驗證的知識地圖整理成出題及學習所需的資料。

主要內容：
- 保存概念、重點和對應引文的順序。
- 把先備關係放入需要先備的概念。
關係：由教材發布、study_sessions 及 assessment_state 呼叫，輸入為已驗證的地圖文件。
流程位置：已驗證知識地圖 → 學習脈絡（本模組） → 固定的學習計畫、學習紀錄及題組。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

@dataclass(frozen=True)
class EvidenceContext:
    evidence_id: str
    page: int
    quote: str
    source_locator: dict[str, Any]


@dataclass(frozen=True)
class ClaimContext:
    claim_id: str
    text: str
    evidence: tuple[EvidenceContext, ...]


@dataclass(frozen=True)
class ConceptContext:
    concept_id: str
    label: str
    claims: tuple[ClaimContext, ...]
    prerequisite_ids: tuple[str, ...]


@dataclass(frozen=True)
class MapContext:
    material_id: UUID
    knowledge_structure_revision: str
    concepts: tuple[ConceptContext, ...]
    initial_learning_path: tuple[str, ...]


def _context_from_validated_document(
    material_id: UUID, document: dict[str, Any]
) -> MapContext:
    evidence_by_id = {item["evidence_id"]: item for item in document["evidence"]}
    prerequisites: dict[str, list[str]] = {
        concept["concept_id"]: [] for concept in document["concepts"]
    }
    # 先備關係從先學概念指向後學概念，將來源收在目標底下供導覽查詢。
    for relation in document["relations"]:
        if relation["type"] == "prerequisite":
            prerequisites[relation["target_concept_id"]].append(
                relation["source_concept_id"]
            )
    concepts = []
    for concept in document["concepts"]:
        claims = []
        for claim in concept["claims"]:
            # 同一筆 Evidence 可引用多個片段，按原片段次序合併，再依重點的引用清單取出。
            quotes: dict[str, list[str]] = {}
            for span in claim["source_spans"]:
                quotes.setdefault(span["evidence_id"], []).append(span["quote"])
            claims.append(
                ClaimContext(
                    claim["claim_id"],
                    claim["text"],
                    tuple(
                        EvidenceContext(
                            reference,
                            evidence_by_id[reference]["page"],
                            " ".join(quotes.get(reference, ())),
                            evidence_by_id[reference]["source_locator"],
                        )
                        for reference in claim["evidence_refs"]
                    ),
                )
            )
        concepts.append(
            ConceptContext(
                concept["concept_id"],
                concept["label"],
                tuple(claims),
                tuple(prerequisites[concept["concept_id"]]),
            )
        )
    return MapContext(
        material_id,
        document["revision"],
        tuple(concepts),
        tuple(step["concept_id"] for step in document["initial_learning_path"]),
    )
