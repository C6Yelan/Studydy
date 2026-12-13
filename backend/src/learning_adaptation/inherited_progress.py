"""將歷次地圖中未變 Claim 的作答證據投影到指定版本。

主要內容：
- 舊焦點唯一對應到新版概念時，提供開始學習的落點。
- 將舊版作答對應到未改變的重點。
- 整個概念的重點完整對應時，沿用可承接的題組通過結果。
關係：供 study_sessions、learner_progress、learning_insights 和 goal_metrics 使用；依賴各版已發布的學習索引與作答。
流程位置：舊版學習紀錄及新版地圖 → 比對與承接（本模組） → 新版焦點、進度及目標證據。
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select

from knowledge_map.source_identity import unchanged_claims
from runtime.storage.tables import (
    AssessmentSet,
    KnowledgeStructure,
    MaterialProcessingRun,
    StudySession,
)

from .answer_events import _read_events
from .study_sessions import _row, _validate_plan


@dataclass(frozen=True)
class InheritedAnswerEvidence:
    target_concept_id: str
    target_claim_id: str
    semantic_identity: str
    is_correct: bool
    mastery_qualified: bool
    created_at: datetime
    answer_event_id: UUID
    assisted: bool = False


def preferred_focus(session, owner, material_id, revision):
    current = session.scalar(
        select(KnowledgeStructure).where(
            KnowledgeStructure.learner_id == owner,
            KnowledgeStructure.material_id == material_id,
            KnowledgeStructure.structure_revision == revision,
        )
    )
    run = session.get(MaterialProcessingRun, current.run_id)
    if not run.base_revision:
        return None

    previous_study = session.scalar(
        select(StudySession)
        .where(
            StudySession.learner_id == owner,
            StudySession.material_id == material_id,
            StudySession.knowledge_structure_revision == run.base_revision,
            StudySession.status.in_(("active", "no_safe")),
        )
        .order_by(StudySession.started_at.desc())
        .limit(1)
    )
    if previous_study is None or previous_study.current_concept_id is None:
        return None

    previous_structure = session.scalar(
        select(KnowledgeStructure).where(
            KnowledgeStructure.learner_id == owner,
            KnowledgeStructure.material_id == material_id,
            KnowledgeStructure.structure_revision == run.base_revision,
        )
    )
    if previous_structure is None:
        return None

    matched_concepts = {
        target[0]
        for origin, target in unchanged_claims(
            previous_structure.document, current.document
        ).items()
        if origin[0] == previous_study.current_concept_id
    }
    # 舊焦點若拆到多個新概念，就無法選出唯一的接續位置。
    return next(iter(matched_concepts)) if len(matched_concepts) == 1 else None


def _matching_inherited_claims(previous, plan):
    # 與 unchanged_claims 相同的一對一來源／文字簽章，簽章在發布時固定。
    return {
        tuple(origins[0]): tuple(plan["claim_signatures"][identity][0])
        for identity, origins in previous["claim_signatures"].items()
        if len(origins) == 1
        and len(plan["claim_signatures"].get(identity, [])) == 1
    }


def _matching_inherited_concept(origin, previous_claims, matches, current_claims):
    targets = [
        matches.get((origin, claim)) for claim in previous_claims[origin]
    ]
    if not targets or any(target is None for target in targets):
        return None
    target_ids = {target[0] for target in targets}
    if len(target_ids) != 1:
        return None
    target_id = next(iter(target_ids))
    # 只有整個觀念的重點完整且唯一匹配，才能承接通過結果。
    if {target[1] for target in targets} != current_claims[target_id]:
        return None
    return target_id


def inherited_progress(session, learner, material_id, revision, plan, *, include_cycles=True):
    from runtime.storage.knowledge_reads import learning
    from .assessment_state import _cycle

    snapshot = session.info.get("read_snapshot")
    cache = snapshot["inherited"] if snapshot is not None else None
    key = (
        learner.learner_id,
        material_id,
        revision,
        include_cycles,
    )
    if cache is not None and key in cache:
        return cache[key]
    # 此處只需版本時間與 run，不再解碼一次完整教材 JSON。
    current = session.execute(
        select(KnowledgeStructure.run_id, KnowledgeStructure.created_at).where(
            KnowledgeStructure.learner_id == learner.learner_id,
            KnowledgeStructure.material_id == material_id,
            KnowledgeStructure.structure_revision == revision,
        )
    ).one_or_none()
    if current is None:
        raise ValueError("KNOWLEDGE_STRUCTURE_UNAVAILABLE")
    run = session.get(MaterialProcessingRun, current.run_id)
    if run.base_revision is None:
        return (), []

    previous_sessions = session.execute(
        select(StudySession.study_session_id, StudySession.knowledge_structure_revision)
        .join(
            KnowledgeStructure,
            (
                (KnowledgeStructure.learner_id == StudySession.learner_id)
                & (KnowledgeStructure.material_id == StudySession.material_id)
                & (
                    KnowledgeStructure.structure_revision
                    == StudySession.knowledge_structure_revision
                )
            ),
        )
        .where(
            StudySession.learner_id == learner.learner_id,
            StudySession.material_id == material_id,
            KnowledgeStructure.created_at < current.created_at,
        )
        .order_by(StudySession.started_at, StudySession.study_session_id)
    ).all()

    inherited = []
    latest_cycles = {}
    current_claims = {
        concept["concept_id"]: set(concept["claim_ids"]) for concept in plan["concepts"]
    }
    for session_id, previous_revision in previous_sessions:
        previous = learning(session, learner.learner_id, material_id, previous_revision)
        matches = _matching_inherited_claims(previous, plan)
        if not matches:
            continue
        previous_study = _row(session, learner.learner_id, session_id)
        _validate_plan(previous_study, previous)
        previous_claims = {
            concept["concept_id"]: set(concept["claim_ids"])
            for concept in previous["concepts"]
        }
        for root in (
            session.scalars(
                select(AssessmentSet).where(
                    AssessmentSet.study_session_id == session_id,
                    AssessmentSet.kind == "diagnostic",
                )
            )
            if include_cycles
            else ()
        ):
            cycle = {
                key: value
                for key, value in _cycle(session, previous_study, root).items()
                if key not in ("points", "can_create_remediation")
            }
            target_id = _matching_inherited_concept(
                cycle["concept_id"], previous_claims, matches, current_claims
            )
            if target_id is None:
                continue
            order = (root.created_at, str(root.set_id))
            if target_id in latest_cycles and latest_cycles[target_id][0] >= order:
                continue
            # 完成事實不因後續練習失誤而撤銷。
            inherited_cycle = None
            if cycle["outcome"] == "passed" and cycle["active_set_id"] is None:
                inherited_cycle = {
                    **cycle,
                    "concept_id": target_id,
                    "inherited_from": {
                        "study_session_id": str(session_id),
                        "knowledge_structure_revision": previous_revision,
                        "run_id": previous["run_id"],
                    },
                }
            if inherited_cycle is not None:
                latest_cycles[target_id] = (order, inherited_cycle)
        # 作答可按未變的重點逐筆承接，即使整個概念無法承接通過結果。
        for event in _read_events(session, previous_study):
            target = matches.get((event.target_concept_id, event.target_claim_id))
            if target is not None:
                inherited.append(
                    InheritedAnswerEvidence(
                        *target,
                        event.semantic_identity,
                        event.is_correct,
                        event.mastery_qualified,
                        event.created_at,
                        event.answer_event_id,
                        event.assisted,
                    )
                )
    result = (
        tuple(inherited),
        [latest_cycles[key][1] for key in sorted(latest_cycles)],
    )
    if cache is not None:
        cache[key] = result
        # 已取得完整繼承結果時，題組的作答證據檢查可直接重用其中的 events。
        cache[(*key[:3], False)] = (result[0], [])
    return result
