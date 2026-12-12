"""選出可出題的教材重點，並由作答推導重點與概念的完成狀態。

主要內容：
- 從教材敘述及原文組成各概念的可檢測重點計畫。
- 依作答順序判定重點是否完成，再整理概念狀態與弱點。
關係：由教材發布建立固定計畫，供題組、進度、診斷及目標計量使用。
流程位置：已驗證的學習脈絡與作答 → 重點計畫及完成規則（本模組） → 出題、導覽和學習計量。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from typing import TYPE_CHECKING
import unicodedata

if TYPE_CHECKING:
    from .answer_events import StoredAnswerEvent
from .map_context import MapContext


class ConceptLearningState(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    concept_id: str
    label: str
    status: str
    attempts: int
    correct_answers: int
    qualified_correct_items: int
    covered_claim_ids: list[str]
    completed_claim_ids: list[str]
    weak_claim_ids: list[str]
    unavailable_claim_ids: list[str] = []
    assessable_claim_ids: list[str] = []
    latest_is_correct: bool | None


def claim_completion(events) -> tuple[bool, int]:
    """初答正確即完成；答錯後須連續答對兩道不同題，完成後不撤銷。"""
    correct_questions = set()
    for index, event in enumerate(events):
        if not event.is_correct:
            correct_questions.clear()
        else:
            # 以題意身分計數，反覆答對同一道題不足以完成補強。
            correct_questions.add(event.semantic_identity)
            if index == 0 or len(correct_questions) >= 2:
                return True, len(correct_questions)
    return False, len(correct_questions)


def plan_concept_content(concept):
    targets, excluded, known = [], [], {}
    for claim in concept.claims:
        # 上游可能把完整定義／假設標成 heading；出題資格依引用內容，不能只靠版面類型。
        if not any(item.quote.strip() for item in claim.evidence):
            excluded.append(
                {"claim_id": claim.claim_id, "reason": "no_content_evidence"}
            )
            continue
        # 只合併相同來源與文字的重點；保留大小寫、數值與條件，不猜測語意等價。
        identity = (
            unicodedata.normalize("NFC", " ".join(claim.text.split())),
            tuple(sorted(item.evidence_id for item in claim.evidence)),
        )
        if identity in known:
            targets[known[identity]]["covered_claim_ids"].append(claim.claim_id)
            continue
        known[identity] = len(targets)
        targets.append(
            {
                "claim_id": claim.claim_id,
                "covered_claim_ids": [claim.claim_id],
                "reason": "distinct_grounded_point",
            }
        )
    return {
        "policy": "single-concept-grounded-points/v1",
        "concept_id": concept.concept_id,
        "point_count": len(concept.claims),
        "targets": targets,
        "excluded": excluded,
    }


def progress_plan(context: MapContext) -> dict:
    """發布時計算固定的可檢測重點，日常進度不必再讀文字與全部 Evidence。"""
    return {
        "knowledge_structure_revision": context.knowledge_structure_revision,
        "initial_learning_path": list(context.initial_learning_path),
        "concepts": [
            {
                "concept_id": concept.concept_id,
                "label": concept.label,
                "claim_ids": [claim.claim_id for claim in concept.claims],
                "prerequisite_ids": list(concept.prerequisite_ids),
                "targets": plan_concept_content(concept)["targets"],
            }
            for concept in context.concepts
        ],
    }


def derive_learning_states(
    plan: dict,
    events: tuple[StoredAnswerEvent, ...],
    *,
    unavailable_claim_ids: set[str] | None = None,
    completed_concept_ids: set[str] | None = None,
) -> tuple[ConceptLearningState, ...]:
    """主要狀態僅由完成規則投影；系統無法出題不算使用者答錯。"""
    unavailable = unavailable_claim_ids or set()
    states = []
    by_concept = {}
    for event in events:
        by_concept.setdefault(event.target_concept_id, []).append(event)
    for concept in plan["concepts"]:
        concept_events = by_concept.get(concept["concept_id"], [])
        completed, covered, weak, assessable = set(), set(), set(), set()
        for target in concept["targets"]:
            ids = set(target["covered_claim_ids"])
            history = [
                event for event in concept_events if event.target_claim_id in ids
            ]
            done, _ = claim_completion(history)
            if history:
                covered.update(ids)
            if done:
                completed.update(ids)
            if not ids.intersection(unavailable):
                assessable.update(ids)
                if history and not done:
                    weak.update(ids)
        # 曾完成的重點保留完成事實；目前無題的重點不形成補強 gate。
        if concept["concept_id"] in (completed_concept_ids or set()) or (
            assessable and assessable <= completed
        ):
            status = "completed"
            weak.clear()
        elif weak:
            status = "needs_review"
        elif concept_events:
            status = "in_progress"
        else:
            status = "not_started"
        claims = concept["claim_ids"]
        states.append(
            ConceptLearningState(
                concept_id=concept["concept_id"],
                label=concept["label"],
                status=status,
                attempts=len(concept_events),
                correct_answers=sum(event.is_correct for event in concept_events),
                qualified_correct_items=len(
                    {
                        event.semantic_identity
                        for event in concept_events
                        if event.is_correct and event.mastery_qualified
                    }
                ),
                covered_claim_ids=[claim for claim in claims if claim in covered],
                completed_claim_ids=[claim for claim in claims if claim in completed],
                weak_claim_ids=[claim for claim in claims if claim in weak],
                assessable_claim_ids=[claim for claim in claims if claim in assessable],
                unavailable_claim_ids=[
                    claim for claim in claims if claim not in assessable
                ],
                latest_is_correct=concept_events[-1].is_correct
                if concept_events
                else None,
            )
        )
    return tuple(states)
