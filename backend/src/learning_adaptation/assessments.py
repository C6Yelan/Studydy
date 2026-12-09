"""從模型候選題選出有原文依據的題目，並核對保存的題目文件。

主要內容：
- 檢查題幹、選項、引句和解析，交給模型獨立解題及判斷重複。
- 產生公開題目、私有答案與生成來源三份文件。
- 讀回時核對三份文件和建立題目時的題組設定。
關係：由 assessment_sets 生成及發布題目，供 assessment_state 和 answer_events 讀取；模型呼叫沿用 runtime.semantic_service。
流程位置：可檢測重點與原文 → 選題及文件核對（本模組） → 題組發布、作答及回饋。
修改時要注意：題目 ID、選項 ID 及三份文件共用的 revision 已隨題目保存。變更計算方式會影響待發布題目的身分核對。
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from hashlib import sha256
import json
import re
from typing import Any
import unicodedata
from uuid import UUID

from sqlalchemy import case, or_, select

from content_identity import canonical_sha256
from runtime import model_calls
from runtime.material_runtime import ASSESSMENT_POLICY
from runtime.semantic_service import request_semantics, semantic_client
from runtime.storage.tables import (
    Assessment,
    StudySession,
    AssessmentSet,
    AssessmentSetItem,
)

from .idempotency import key_digest
from .map_context import ClaimContext, ConceptContext


_QUALITY_ISSUES = (
    "trivial_focus",
    "answer_cue",
    "unclear_wording",
    "uneven_options",
    "weak_distractors",
)
_PRIOR_LIMIT = 8
_PRIOR_CONTEXT_MAX_BYTES = 12000


def _valid_quality_issues(value: Any) -> bool:
    return (
        isinstance(value, list)
        and len(value) <= len(_QUALITY_ISSUES)
        and all(isinstance(item, str) and item in _QUALITY_ISSUES for item in value)
    )


def _quality_rank(issues: list[str]) -> tuple[bool, bool, int]:
    # 只比較已通過正確性檢查的候選；不設品質分數門檻，基礎回憶題仍可發布。
    return "trivial_focus" in issues, "answer_cue" in issues, len(issues)


class AssessmentError(RuntimeError):
    pass


@dataclass(frozen=True)
class StoredAssessment:
    assessment_revision: str
    study_session_id: UUID
    knowledge_structure_revision: str
    question_id: str
    semantic_identity: str = field(repr=False)
    learning_angle: str
    target_concept_id: str
    target_claim_id: str
    public_document: dict[str, Any]
    private_answer_document: dict[str, Any] = field(repr=False)
    generation_provenance: dict[str, Any] = field(repr=False)
    mastery_qualified: bool


# 只擋重複失控；既有樣本題幹最長約 80 字、選項約 50 字。解析是 Gemma 後新增欄位，
# 需完整包含正確答案，上限放寬。
PROMPT_MAX_LENGTH = 1000
OPTION_MAX_LENGTH = 500
RATIONALE_MAX_LENGTH = 2000


def assessment_response_schema() -> dict[str, Any]:
    candidate = {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "learning_angle",
            "novelty",
            "safety",
            "prompt",
            "correct_answer",
            "supporting_evidence_ids",
            "distractors",
            "source_quote",
            "rationale",
        ],
        "properties": {
            "learning_angle": {"type": "string", "minLength": 1},
            "correct_answer": {"type": "string", "minLength": 1, "maxLength": OPTION_MAX_LENGTH},
            "supporting_evidence_ids": {
                "type": "array",
                "minItems": 1,
                "items": {"type": "string"},
            },
            "prompt": {"type": "string", "minLength": 1, "maxLength": PROMPT_MAX_LENGTH},
            "distractors": {
                "type": "array",
                "minItems": 3,
                "maxItems": 3,
                "items": {"type": "string", "minLength": 1, "maxLength": OPTION_MAX_LENGTH},
            },
            "novelty": {"type": "string", "enum": ["distinct", "uncertain"]},
            "safety": {"type": "string", "enum": ["safe", "reject"]},
            "source_quote": {"type": "string", "minLength": 1},
            "rationale": {"type": "string", "minLength": 1, "maxLength": RATIONALE_MAX_LENGTH},
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["schema", "candidates"],
        "properties": {
            "schema": {"type": "string", "const": "assessment-semantics-response/v1"},
            "candidates": {
                "type": "array",
                "minItems": 3,
                "maxItems": 3,
                "items": candidate,
            },
        },
    }


def _clean(value: Any, maximum: int = 4096) -> str:
    if not isinstance(value, str):
        raise AssessmentError("ASSESSMENT_OUTPUT_INVALID")
    cleaned = " ".join(value.split())
    if not cleaned or len(cleaned) > maximum or "\x00" in cleaned:
        raise AssessmentError("ASSESSMENT_OUTPUT_INVALID")
    return cleaned


def _exact(value: Any, maximum: int = 4096) -> str:
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or len(value) > maximum
        or "\x00" in value
    ):
        raise AssessmentError("ASSESSMENT_OUTPUT_INVALID")
    return value


def _normalized(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _key(value: str) -> bytes:
    return key_digest(value, AssessmentError, "ASSESSMENT_REQUEST_INVALID")


def _fingerprint(study_session_id: UUID, revision: str, claim_id: str) -> bytes:
    return sha256(
        json.dumps(
            {
                "study_session_id": str(study_session_id),
                "knowledge_structure_revision": revision,
                "target_claim_id": claim_id,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).digest()


def _question_id(study, concept_id, claim_id, prompt, options):
    return "question:sha256:" + canonical_sha256({
        "study_session_id": str(study.study_session_id),
        "knowledge_structure_revision": study.knowledge_structure_revision,
        "target_concept_id": concept_id,
        "target_claim_id": claim_id,
        "prompt": prompt,
        "options": sorted(options),
    })


def _option_id(question_id, text):
    return "option:sha256:" + canonical_sha256({"question_id": question_id, "text": text})


def _assessment_revision(public, private, provenance):
    return "assessment:sha256:" + canonical_sha256({
        "public": public,
        "private_sha256": canonical_sha256(private),
        "provenance_sha256": canonical_sha256(provenance),
    })


def _runtime_provenance(lock):
    service, settings = lock["semantic_service"], lock["assessment"]
    return {
        "model_id": service["model_id"],
        "model_revision": service["revision"],
        "runtime_lock_sha256": canonical_sha256(lock),
        "policy": settings["policy"],
        "prompt_sha256": sha256(settings["prompt"].encode()).hexdigest(),
        "check_prompt_sha256": sha256(settings["check_prompt"].encode()).hexdigest(),
    }


def _provenance(group):
    """一個題組的保存設定只驗證一次，供同次交易的題目共用。"""
    lock = group.runtime_lock_document
    if not isinstance(lock, dict) or lock.get("schema") != "studydy-runtime-lock/v1":
        raise AssessmentError("ASSESSMENT_UNAVAILABLE")
    try:
        service, settings = lock["semantic_service"], lock["assessment"]
        if settings["policy"] != ASSESSMENT_POLICY:
            raise AssessmentError("ASSESSMENT_UNAVAILABLE")
        if any(
            not isinstance(service[k], str) or not service[k].strip()
            for k in ("model_id", "revision")
        ):
            raise AssessmentError("ASSESSMENT_UNAVAILABLE")
        return _runtime_provenance(lock)
    except (KeyError, TypeError, AttributeError):
        raise AssessmentError("ASSESSMENT_UNAVAILABLE") from None


def _provenance_for_row(session, row, by_set):
    # 依生成該題的題組快照驗證身分。
    group = session.scalar(
        select(AssessmentSet)
        .join(
            AssessmentSetItem,
            AssessmentSetItem.set_id == AssessmentSet.set_id,
        )
        .where(
            AssessmentSetItem.assessment_revision == row.assessment_revision,
            AssessmentSet.study_session_id == row.study_session_id,
            AssessmentSet.knowledge_structure_revision
            == row.knowledge_structure_revision,
        )
    )
    if group is None:
        raise AssessmentError("ASSESSMENT_UNAVAILABLE")
    if group.set_id not in by_set:
        by_set[group.set_id] = _provenance(group)
    return by_set[group.set_id]


def _validate_prepared_identity(row: Assessment) -> None:
    """發布前以待發布文件重算身分，核對即將保存的題目。"""
    public = row.public_document
    private = row.private_answer_document
    provenance = row.generation_provenance
    try:
        options = public["options"]
        option_texts = [option["text"] for option in options]
        question_id = _question_id(
            row, row.target_concept_id, row.target_claim_id, public["prompt"], option_texts
        )
        semantic_identity = "assessment-semantic:sha256:" + canonical_sha256(
            {
                "prompt": _normalized(public["prompt"]),
                "correct": _normalized(private["correct_answer"]),
            }
        )
        public_core = {
            key: value for key, value in public.items() if key != "assessment_revision"
        }
        private_core = {
            key: value for key, value in private.items() if key != "assessment_revision"
        }
        provenance_core = {
            key: value
            for key, value in provenance.items()
            if key != "assessment_revision"
        }
        revision = _assessment_revision(public_core, private_core, provenance_core)
    except (KeyError, TypeError, ValueError):
        raise AssessmentError("ASSESSMENT_UNAVAILABLE") from None
    if (
        revision != row.assessment_revision
        or row.question_id != question_id
        or row.semantic_identity != semantic_identity
        or any(option["option_id"] != _option_id(question_id, option["text"]) for option in options)
        or bytes(row.request_fingerprint)
        != _fingerprint(
            row.study_session_id,
            row.knowledge_structure_revision,
            row.target_claim_id,
        )
    ):
        raise AssessmentError("ASSESSMENT_UNAVAILABLE")


def _stored(row: Assessment, expected_provenance: dict) -> StoredAssessment:
    public = row.public_document
    private = row.private_answer_document
    provenance = row.generation_provenance
    if not all(isinstance(value, dict) for value in (public, private, provenance)):
        raise AssessmentError("ASSESSMENT_UNAVAILABLE")
    public_fields = {
        "schema",
        "assessment_revision",
        "study_session_id",
        "knowledge_structure_revision",
        "question_id",
        "target_concept_id",
        "target_claim_id",
        "source_evidence_ids",
        "question_type",
        "prompt",
        "options",
    }
    private_fields = {
        "schema",
        "assessment_revision",
        "question_id",
        "correct_option_id",
        "correct_answer",
        "rationale",
        "source_quote",
    }
    provenance_fields = {
        "schema",
        "assessment_revision",
        "runtime_lock_sha256",
        "model_id",
        "model_revision",
        "policy",
        "source_evidence_ids",
        "learning_angle",
        "novelty",
        "mastery_qualified",
    }
    provenance_fields.update(
        {
            "verification",
            "quality_selection",
            "compared_assessment_revisions",
            "prompt_sha256",
            "check_prompt_sha256",
        }
    )
    # 以原題組保存的設定為準，避免改寫文件並重算 revision 後就能換掉生成來源。
    if any(provenance.get(key) != value for key, value in expected_provenance.items()):
        raise AssessmentError("ASSESSMENT_UNAVAILABLE")
    try:
        options = public["options"]
        option_ids = [option["option_id"] for option in options]
        option_texts = [option["text"] for option in options]
    except (KeyError, TypeError, ValueError):
        raise AssessmentError("ASSESSMENT_UNAVAILABLE") from None
    if (
        set(public) != public_fields
        or set(private) != private_fields
        or set(provenance) != provenance_fields
        or public["schema"] != "single-choice-assessment/v1"
        or private["schema"] != "single-choice-answer/v1"
        or provenance["schema"] != "assessment-generation-provenance/v1"
        or public["assessment_revision"] != row.assessment_revision
        or private["assessment_revision"] != row.assessment_revision
        or provenance["assessment_revision"] != row.assessment_revision
        or public["study_session_id"] != str(row.study_session_id)
        or public["knowledge_structure_revision"] != row.knowledge_structure_revision
        or public["question_id"] != row.question_id
        or private["question_id"] != row.question_id
        or public["target_concept_id"] != row.target_concept_id
        or re.fullmatch(r"concept:sha256:[0-9a-f]{64}", row.target_concept_id) is None
        or public["target_claim_id"] != row.target_claim_id
        or re.fullmatch(r"claim:sha256:[0-9a-f]{64}", row.target_claim_id) is None
        or public["question_type"] != "single_choice"
        or not isinstance(public["prompt"], str)
        or not public["prompt"].strip()
        or not isinstance(options, list)
        or len(options) != 4
        or any(
            not isinstance(option, dict)
            or set(option) != {"option_id", "text"}
            or not isinstance(option["text"], str)
            or not option["text"].strip()
            for option in options
        )
        or option_ids != sorted(option_ids)
        or len(option_ids) != len(set(option_ids))
        or len(option_texts) != len(set(option_texts))
        or private["correct_option_id"] not in option_ids
        or private["correct_answer"]
        != next(
            option["text"]
            for option in options
            if option["option_id"] == private["correct_option_id"]
        )
        or not isinstance(private["rationale"], str)
        or not private["rationale"].strip()
        or private["correct_answer"] not in private["rationale"]
        or not isinstance(public["source_evidence_ids"], list)
        or not public["source_evidence_ids"]
        or len(public["source_evidence_ids"]) != len(set(public["source_evidence_ids"]))
        or any(
            not isinstance(reference, str)
            or re.fullmatch(r"evidence:sha256:[0-9a-f]{64}", reference) is None
            for reference in public["source_evidence_ids"]
        )
        or provenance["source_evidence_ids"] != public["source_evidence_ids"]
        or re.fullmatch(r"[0-9a-f]{64}", provenance["runtime_lock_sha256"]) is None
        or not isinstance(provenance["model_id"], str)
        or not provenance["model_id"]
        or not isinstance(provenance["model_revision"], str)
        or not provenance["model_revision"]
        or provenance["policy"] != ASSESSMENT_POLICY
        or not isinstance(private["source_quote"], str)
        or not private["source_quote"].strip()
        or provenance["learning_angle"] != row.learning_angle
        or not isinstance(row.learning_angle, str)
        or not row.learning_angle.strip()
        or provenance["novelty"] not in {"distinct", "uncertain"}
        or type(provenance["mastery_qualified"]) is not bool
        or provenance["mastery_qualified"] != row.mastery_qualified
        or len(bytes(row.request_idempotency_key_sha256)) != 32
        or len(bytes(row.request_fingerprint)) != 32
    ):
        raise AssessmentError("ASSESSMENT_UNAVAILABLE")
    verification = provenance["verification"]
    if (
        not isinstance(verification, dict)
        or set(verification)
        != {"options", "selected_option_index", "duplicate_prior_index"}
        or verification["options"] != sorted(option_texts, key=_normalized)
        or type(verification["selected_option_index"]) is not int
        or not 0 <= verification["selected_option_index"] < 4
        or verification["options"][verification["selected_option_index"]]
        != private["correct_answer"]
        or verification["duplicate_prior_index"] is not None
        or row.mastery_qualified is not True
    ):
        raise AssessmentError("ASSESSMENT_UNAVAILABLE")
    quality = provenance["quality_selection"]
    compared = provenance["compared_assessment_revisions"]
    if (
        not isinstance(quality, dict)
        or set(quality)
        != {
            "candidate_index",
            "checked_candidate_count",
            "safe_candidate_count",
            "issues",
        }
        or any(
            type(quality[key]) is not int
            for key in (
                "candidate_index",
                "checked_candidate_count",
                "safe_candidate_count",
            )
        )
        or not 1
        <= quality["safe_candidate_count"]
        <= quality["checked_candidate_count"]
        <= 3
        or not 0 <= quality["candidate_index"] < quality["checked_candidate_count"]
        or not _valid_quality_issues(quality["issues"])
        or not isinstance(compared, list)
        or len(compared) > _PRIOR_LIMIT
        or any(
            not isinstance(item, str)
            or re.fullmatch(r"assessment:sha256:[0-9a-f]{64}", item) is None
            for item in compared
        )
        or len(compared) != len(set(compared))
        or any(
            not isinstance(provenance[key], str)
            or re.fullmatch(r"[0-9a-f]{64}", provenance[key]) is None
            for key in ("prompt_sha256", "check_prompt_sha256")
        )
    ):
        raise AssessmentError("ASSESSMENT_UNAVAILABLE")
    return StoredAssessment(
        row.assessment_revision,
        row.study_session_id,
        row.knowledge_structure_revision,
        row.question_id,
        row.semantic_identity,
        row.learning_angle,
        row.target_concept_id,
        row.target_claim_id,
        deepcopy(row.public_document),
        deepcopy(row.private_answer_document),
        deepcopy(row.generation_provenance),
        row.mastery_qualified,
    )


def _request(
    study: StudySession,
    concept: ConceptContext,
    claim: ClaimContext,
    prior: list[StoredAssessment],
) -> dict[str, Any]:
    return {
        "schema": "assessment-semantics-request/v1",
        "knowledge_structure_revision": study.knowledge_structure_revision,
        "concept": {"concept_id": concept.concept_id, "label": concept.label},
        "claim": {
            "claim_id": claim.claim_id,
            "text": claim.text,
            "evidence": [
                {"evidence_id": evidence.evidence_id, "exact_text": evidence.quote}
                for evidence in claim.evidence
            ],
        },
        "prior_questions": [
            {
                "learning_angle": row.learning_angle,
                "prompt": row.public_document["prompt"],
                "correct_answer": row.private_answer_document["correct_answer"],
            }
            for row in prior
        ],
    }


def _prior_questions(
    session, study: StudySession, claim: ClaimContext
) -> list[StoredAssessment]:
    """同 session／exact KS 的有限比較集合；跨 Claim 同來源者優先，不宣稱全歷史去重。"""
    overlap = or_(
        *(
            Assessment.public_document["source_evidence_ids"].contains(
                [item.evidence_id]
            )
            for item in claim.evidence
        )
    )
    rows = session.scalars(
        select(Assessment)
        .where(
            Assessment.study_session_id == study.study_session_id,
            Assessment.knowledge_structure_revision
            == study.knowledge_structure_revision,
        )
        .order_by(
            case(
                (Assessment.target_claim_id == claim.claim_id, 0),
                (overlap, 1),
                (Assessment.target_concept_id == study.current_concept_id, 2),
                else_=3,
            ),
            Assessment.created_at.desc(),
            Assessment.assessment_revision,
        )
        .limit(32)
    )
    prior, size = [], 0
    by_set = {}
    for row in rows:
        stored = _stored(row, _provenance_for_row(session, row, by_set))
        # 兩個 prompt 都放完整題目；只限比較集合，不截斷來源或題幹。
        entry = {
            "prompt": row.public_document["prompt"],
            "options": row.public_document["options"],
            "correct_answer": row.private_answer_document["correct_answer"],
            "learning_angle": row.learning_angle,
        }
        cost = len(json.dumps(entry, ensure_ascii=False).encode("utf-8"))
        if size + cost > _PRIOR_CONTEXT_MAX_BYTES:
            continue
        prior.append(stored)
        size += cost
        if len(prior) == _PRIOR_LIMIT:
            break
    return prior


def _candidate(
    candidate: Any, claim: ClaimContext, used_identities: set[str],
) -> dict[str, Any] | None:
    fields = {
        "learning_angle",
        "novelty",
        "safety",
        "prompt",
        "correct_answer",
        "supporting_evidence_ids",
        "distractors",
        "source_quote",
        "rationale",
    }
    if (
        not isinstance(candidate, dict)
        or set(candidate) != fields
        or candidate.get("safety") != "safe"
        or candidate.get("novelty") not in {"distinct", "uncertain"}
    ):
        return None
    try:
        angle = _clean(candidate["learning_angle"], 256)
        prompt = _clean(candidate["prompt"])
        correct = _exact(candidate["correct_answer"])
        source_quote = _exact(candidate["source_quote"])
        rationale = _clean(candidate["rationale"])
    except AssessmentError:
        return None
    evidence = {item.evidence_id: item.quote for item in claim.evidence}
    references = candidate["supporting_evidence_ids"]
    distractors = candidate["distractors"]
    if (
        not isinstance(references, list)
        or not references
        or any(not isinstance(reference, str) for reference in references)
        or len(references) != len(set(references))
        or any(reference not in evidence for reference in references)
        or not any(source_quote in evidence[reference] for reference in references)
        or correct not in rationale
        or not isinstance(distractors, list)
        or len(distractors) != 3
        or any(reference in prompt for reference in evidence)
    ):
        return None
    options = [correct]
    # 選項在其他句子出現不代表它能回答本題；語意安全由 Gemma 判斷。
    for distractor in distractors:
        try:
            text = _clean(distractor)
        except AssessmentError:
            return None
        if any(reference in text for reference in evidence):
            return None
        options.append(text)
    normalized = [_normalized(option) for option in options]
    if len(normalized) != len(set(normalized)):
        return None
    semantic_identity = "assessment-semantic:sha256:" + canonical_sha256(
        {"prompt": _normalized(prompt), "correct": _normalized(correct)}
    )
    if semantic_identity in used_identities:
        return None
    return {
        "learning_angle": angle,
        "novelty": candidate["novelty"],
        "prompt": prompt,
        "correct_answer": correct,
        "source_quote": source_quote,
        "rationale": rationale,
        "supporting_evidence_ids": references,
        "options": options,
        "semantic_identity": semantic_identity,
    }


def assessment_check_schema(count: int, prior_count: int) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["schema", "verdicts"],
        "properties": {
            "schema": {"type": "string", "const": "assessment-check-response/v1"},
            "verdicts": {
                "type": "array",
                "minItems": count,
                "maxItems": count,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": [
                        "question_index",
                        "answer_status",
                        "selected_option_index",
                        "duplicate_prior_index",
                        "quality_issues",
                    ],
                    "properties": {
                        "question_index": {
                            "type": "integer",
                            "minimum": 0,
                            "maximum": count - 1,
                        },
                        "answer_status": {
                            "type": "string",
                            "enum": ["unique", "none", "multiple"],
                        },
                        "selected_option_index": {
                            "type": ["integer", "null"],
                            "minimum": 0,
                            "maximum": 3,
                        },
                        "duplicate_prior_index": (
                            {
                                "type": ["integer", "null"],
                                "minimum": 0,
                                "maximum": prior_count - 1,
                            }
                            if prior_count
                            else {"type": "null"}
                        ),
                        "quality_issues": {
                            "type": "array",
                            "maxItems": len(_QUALITY_ISSUES),
                            "items": {"type": "string", "enum": list(_QUALITY_ISSUES)},
                        },
                    },
                },
            },
        },
    }


def _checked_candidate(client, runtime_lock, claim, candidates, prior, semantic_call):
    if not candidates:
        return None
    # 排序選項，避免複核模型利用生成器把正解放在首位的習慣。
    questions = [
        {
            "question_index": index,
            "prompt": candidate["prompt"],
            "options": sorted(candidate["options"], key=_normalized),
        }
        for index, candidate in enumerate(candidates)
    ]
    response = semantic_call(
        client,
        runtime_lock=runtime_lock,
        task="assessment_check",
        tags=model_calls.tags(feature="assessment_check"),
        request={
            "schema": "assessment-check-request/v1",
            "claim": claim.text,
            "evidence": [
                {"evidence_id": item.evidence_id, "exact_text": item.quote}
                for item in claim.evidence
            ],
            "questions": questions,
            "prior_questions": [
                {
                    "question_index": index,
                    "prompt": item.public_document["prompt"],
                    "options": [
                        option["text"] for option in item.public_document["options"]
                    ],
                }
                for index, item in enumerate(prior)
            ],
        },
        response_schema=assessment_check_schema(len(questions), len(prior)),
    )
    if (
        not isinstance(response, dict)
        or set(response) != {"schema", "verdicts"}
        or response["schema"] != "assessment-check-response/v1"
        or not isinstance(response["verdicts"], list)
        or len(response["verdicts"]) != len(questions)
    ):
        raise AssessmentError("ASSESSMENT_CHECK_INVALID")
    checked = {}
    for verdict in response["verdicts"]:
        if not isinstance(verdict, dict) or set(verdict) != {
            "question_index",
            "answer_status",
            "selected_option_index",
            "duplicate_prior_index",
            "quality_issues",
        }:
            raise AssessmentError("ASSESSMENT_CHECK_INVALID")
        index, selected, duplicate = (
            verdict[key]
            for key in (
                "question_index",
                "selected_option_index",
                "duplicate_prior_index",
            )
        )
        if (
            type(index) is not int
            or not 0 <= index < len(questions)
            or index in checked
            or verdict["answer_status"] not in {"unique", "none", "multiple"}
            or (
                selected is not None
                and (type(selected) is not int or not 0 <= selected < 4)
            )
            or (
                duplicate is not None
                and (type(duplicate) is not int or not 0 <= duplicate < len(prior))
            )
            or (verdict["answer_status"] == "unique") != (selected is not None)
            or not _valid_quality_issues(verdict["quality_issues"])
        ):
            raise AssessmentError("ASSESSMENT_CHECK_INVALID")
        # 重複列出同一品質提示只算一次，不因此把正確題目判成不可用。
        checked[index] = {
            **verdict,
            "quality_issues": list(dict.fromkeys(verdict["quality_issues"])),
        }
    # 先留下獨立解出同一正解、且在比較範圍內未被判為重複的題目，再依品質選題。
    safe = []
    for index, candidate in enumerate(candidates):
        verdict = checked[index]
        selected = verdict["selected_option_index"]
        if (
            verdict["answer_status"] == "unique"
            and verdict["duplicate_prior_index"] is None
            and questions[index]["options"][selected] == candidate["correct_answer"]
        ):
            safe.append(index)
    if not safe:
        return None
    index = min(safe, key=lambda item: _quality_rank(checked[item]["quality_issues"]))
    return {
        **candidates[index],
        "verification": {
            "options": questions[index]["options"],
            "selected_option_index": checked[index]["selected_option_index"],
            "duplicate_prior_index": None,
        },
        "quality_selection": {
            "candidate_index": index,
            "checked_candidate_count": len(candidates),
            "safe_candidate_count": len(safe),
            "issues": checked[index]["quality_issues"],
        },
        "compared_assessment_revisions": [item.assessment_revision for item in prior],
    }


def _documents(
    study: StudySession,
    concept: ConceptContext,
    claim: ClaimContext,
    candidate: dict[str, Any],
    *,
    runtime_provenance: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    question_id = _question_id(
        study, concept.concept_id, claim.claim_id, candidate["prompt"], candidate["options"]
    )
    option_documents = sorted(
        (
            {"option_id": _option_id(question_id, text), "text": text}
            for text in candidate["options"]
        ),
        key=lambda option: option["option_id"],
    )
    correct_option_id = next(
        option["option_id"]
        for option in option_documents
        if option["text"] == candidate["correct_answer"]
    )
    # 待發布題目已通過獨立的來源解題與重複檢查。
    # novelty 與 learning_angle 僅記錄於 provenance，不改題目的採計資格。
    mastery_qualified = True
    public_core = {
        "schema": "single-choice-assessment/v1",
        "study_session_id": str(study.study_session_id),
        "knowledge_structure_revision": study.knowledge_structure_revision,
        "question_id": question_id,
        "target_concept_id": concept.concept_id,
        "target_claim_id": claim.claim_id,
        "source_evidence_ids": candidate["supporting_evidence_ids"],
        "question_type": "single_choice",
        "prompt": candidate["prompt"],
        "options": option_documents,
    }
    # 原文引句、解析及正解選項隨私有答案保存，公開題目可在交卷前送出。
    private_core = {
        "schema": "single-choice-answer/v1",
        "question_id": question_id,
        "correct_option_id": correct_option_id,
        "correct_answer": candidate["correct_answer"],
        "rationale": candidate["rationale"],
        "source_quote": candidate["source_quote"],
    }
    provenance_core = {
        "schema": "assessment-generation-provenance/v1",
        "runtime_lock_sha256": runtime_provenance["runtime_lock_sha256"],
        "model_id": runtime_provenance["model_id"],
        "model_revision": runtime_provenance["model_revision"],
        "policy": runtime_provenance["policy"],
        "source_evidence_ids": candidate["supporting_evidence_ids"],
        "learning_angle": candidate["learning_angle"],
        "novelty": candidate["novelty"],
        "mastery_qualified": mastery_qualified,
        "verification": deepcopy(candidate["verification"]),
        "quality_selection": deepcopy(candidate["quality_selection"]),
        "compared_assessment_revisions": list(
            candidate["compared_assessment_revisions"]
        ),
        "prompt_sha256": runtime_provenance["prompt_sha256"],
        "check_prompt_sha256": runtime_provenance["check_prompt_sha256"],
    }
    revision = _assessment_revision(public_core, private_core, provenance_core)
    public = {**public_core, "assessment_revision": revision}
    private = {**private_core, "assessment_revision": revision}
    provenance = {**provenance_core, "assessment_revision": revision}
    return public, private, provenance


def prepare_assessment(
    study,
    concept,
    claim,
    prior,
    used_identities,
    *,
    runtime_lock,
    client=None,
    semantic_call=request_semantics,
):
    """題組中的各題共用安全管線；本函式不開 DB transaction，也不發布題目。"""
    owned = client is None
    http = semantic_client() if owned else client
    try:
        response = semantic_call(
            http,
            runtime_lock=runtime_lock,
            task="assessment",
            request=_request(study, concept, claim, prior),
            response_schema=assessment_response_schema(),
        )
        if (
            not isinstance(response, dict)
            or set(response) != {"schema", "candidates"}
            or response["schema"] != "assessment-semantics-response/v1"
            or not isinstance(response["candidates"], list)
            or len(response["candidates"]) != 3
        ):
            raise AssessmentError("ASSESSMENT_OUTPUT_INVALID")
        candidates = [
            projected
            for item in response["candidates"]
            if (projected := _candidate(item, claim, used_identities)) is not None
        ]
        return _checked_candidate(
            http, runtime_lock, claim, candidates, prior, semantic_call
        )
    finally:
        if owned:
            http.close()
