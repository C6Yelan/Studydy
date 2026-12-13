"""準備語意模型的請求，並把回應中的 Claim 與關係對回原文。

- 依容量切分 Evidence，每批獨立分析本批來源。
- 定義模型回應格式並核對來源引用。
- 將通過的結果寫入語意狀態，供草稿組裝。
關係：pdf_evidence/material_pipeline.py 與 independent_blocks.py 使用本檔。
流程位置：章節與 Evidence → 分批請求及模型回應 → 語意狀態。
修改時要注意：請求欄位及插入順序會影響 token 估算與分批邊界。semantic_blocks 將回應 schema 納入請求簽章，改變它會使既有批次快取無法命中。
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from copy import deepcopy
from dataclasses import dataclass, field
import math
import re
from typing import Any

from content_identity import canonical_sha256
from .source_context import teaching_text
from .claim_literals import (
    LITERAL_PROJECTION, EXCERPT_PROJECTION, LITERAL_REPAIR,
    preserves_literals, quoted_sources,
)

from .structure_rules import (
    MAX_CONCEPT_NAME_LENGTH,
    MAX_RELATION_REASON_LENGTH,
    RELATION_BASIS,
    RELATION_TYPES,
    _GENERIC_REASONS,
    _KEY,
    _text,
)


def build_semantic_bundles(
    context: dict[str, Any],
    *,
    fits: Callable[[dict[str, Any]], bool],
    minimum_page: int = 1,
    minimum_evidence_index: int = 0,
) -> Iterator[dict[str, Any]]:
    """按容量封裝連續的 Evidence。不截斷來源區塊。"""

    excluded = set(context.get("non_content_evidence_ids", []))
    evidence = [
        item
        for index, item in enumerate(context["evidence"])
        if index >= minimum_evidence_index
        and item["evidence_id"] not in excluded
        and item["page"] >= minimum_page
    ]

    def bundle(start: int, end: int) -> dict[str, Any]:
        items = evidence[start:end]
        ids = {item["evidence_id"] for item in items}
        sections = [
            {
                **section,
                "evidence_ids": [ref for ref in section["evidence_ids"] if ref in ids],
            }
            for section in context["sections"]
            if any(ref in ids for ref in section["evidence_ids"])
        ]
        return {"sections": sections, "evidence": items}

    start = 0
    while start < len(evidence):
        # 從最多 8 個區塊開始倍增，找到放不下的上界後二分搜尋，再選不超過容量的最後一個章節邊界。
        low = start
        high = min(start + 8, len(evidence))
        candidate = bundle(start, high)
        while fits(semantic_request(context, candidate)):
            low = high
            if high == len(evidence):
                yield candidate
                return
            high = min(start + (high - start) * 2, len(evidence))
            candidate = bundle(start, high)
        while low + 1 < high:
            middle = (low + high) // 2
            if fits(semantic_request(context, bundle(start, middle))):
                low = middle
            else:
                high = middle
        if low == start:
            raise ValueError("SEMANTIC_INPUT_TOO_LARGE")
        boundaries = [
            end
            for end in range(start + 1, low + 1)
            if (
                end == len(evidence)
                or evidence[end - 1]["section_id"] != evidence[end]["section_id"]
            )
        ]
        end = boundaries[-1] if boundaries else low
        candidate = bundle(start, end)
        # tokenizer 不保證任意字串前綴的 token 數嚴格單調；最終 bundle 再核對。
        if not fits(semantic_request(context, candidate)):
            raise ValueError("SEMANTIC_INPUT_TOO_LARGE")
        yield candidate
        start = end


def semantic_response_schema(
    evidence_handles: list[int]
) -> dict[str, Any]:
    # 短鍵讓每筆模型回應少重複欄位名稱。Claim 的 m 是敘述、s 是引用索引。
    # 概念的 k／l／a／c 是臨時 key、名稱、別名、Claims。關係的 s／t／k／r／e／c 是起點、終點、型別、理由、引用、信心。
    span = {"type": "integer", "enum": evidence_handles}
    claim = {
        "type": "object",
        "additionalProperties": False,
        "required": ["m", "s"],
        "properties": {
            "m": {"type": ["string", "null"], "minLength": 1},
            "s": {"type": "array", "minItems": 1, "items": span},
        },
    }
    concept = {
        "type": "object",
        "additionalProperties": False,
        "required": ["k", "l", "a", "c"],
        "properties": {
            "k": {"type": "string", "minLength": 1},
            "l": {"type": "string", "minLength": 1},
            "a": {"type": "array", "items": {"type": "string", "minLength": 1}},
            "c": {"type": "array", "items": claim},
        },
    }
    relation = {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "s",
            "t",
            "k",
            "r",
            "e",
            "c",
        ],
        "properties": {
            "s": {"type": "string"},
            "t": {"type": "string"},
            "k": {"type": "string", "enum": sorted(RELATION_TYPES)},
            "r": {"type": "string", "minLength": 1},
            "e": {
                "type": "array",
                "minItems": 1,
                "items": {"type": "integer", "minimum": 0},
            },
            "c": {"type": "number", "minimum": 0, "maximum": 1},
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["concepts", "relations"],
        "properties": {
            "concepts": {"type": "array", "items": concept},
            "relations": {"type": "array", "items": relation},
        },
    }


@dataclass
class SemanticState:
    concepts: dict[str, dict[str, Any]] = field(default_factory=dict)
    relations: list[dict[str, Any]] = field(default_factory=list)
    rejected_claims: int = 0
    rejected_relations: int = 0
    literal_repairs: int = 0
    source_review_required: bool = False

def semantic_request(
    context: dict[str, Any], bundle: dict[str, Any]
) -> dict[str, Any]:
    handles = {
        item["evidence_id"]: index for index, item in enumerate(context["evidence"])
    }
    evidence = {item["evidence_id"]: item for item in bundle["evidence"]}
    source_pages = context.get("source_pages")
    return {
        **(
            {
                "spoken_sources": {
                    source_id: metadata
                    for source_id, metadata in context["spoken_sources"].items()
                    if source_id in {
                        source_pages[item["page"] - 1]["source_id"]
                        for item in bundle["evidence"]
                    }
                },
            }
            if context.get("spoken_sources")
            else {}
        ),
        **(
            {
                "source_pages": [
                    # checkpoint JSON 會重排物件欄位；固定提示順序，讓重試的容量估算與批次邊界一致。
                    {
                        key: source_pages[page - 1][key]
                        for key in ("page", "source_id", "normalized_page")
                    }
                    for page in sorted({item["page"] for item in bundle["evidence"]})
                ],
                "source_policy": (
                    "Each source has an independent scope. claim_sources aligns with saved Claims. "
                    "Source order alone does not establish prerequisites."
                    + (
                        " When learning_scopes is supplied, extract teaching content for that source's confirmed goals and topics. "
                        "Adjacent text is context, not permission to add excluded or unrelated topics. Keep necessary definitions and qualifying conditions, "
                        "but do not expand an incidental example, other API option or excluded subject into a new required concept."
                        if context.get("learning_scopes")
                        else ""
                    )
                ),
                **(
                    {
                        "learning_scopes": {
                            identity: scope
                            for identity, scope in context["learning_scopes"].items()
                            if identity
                            in {
                                source_pages[item["page"] - 1]["source_id"]
                                for item in bundle["evidence"]
                            }
                        }
                    }
                    if context.get("learning_scopes")
                    else {}
                ),
            }
            if source_pages
            else {}
        ),
        "sections": [
            {
                "title": teaching_text(section["title"]) or "教材開頭",
                "evidence": [
                    [
                        handles[ref],
                        evidence[ref]["page"],
                        evidence[ref]["kind"],
                        teaching_text(evidence[ref]["exact_text"]),
                    ]
                    for ref in section["evidence_ids"]
                ],
            }
            for section in bundle["sections"]
        ],
    }


def spoken_handles(context):
    pages = context.get("source_pages", [])
    sources = context.get("spoken_sources", {})
    return {
        index for index, item in enumerate(context["evidence"])
        if pages and pages[item["page"] - 1]["source_id"] in sources
    }


def spoken_handles_and_evidence_ids(context):
    handles = spoken_handles(context)
    return handles, {context["evidence"][handle]["evidence_id"] for handle in handles}


def _expand_claim(
    claim: Any, sources: list[dict[str, Any]], *, excerpt_handles=frozenset()
) -> dict[str, Any] | None:
    """一般來源以整塊索引引用。口語來源須用 {e, q} 指定索引與原文節錄，兩種格式不能互換。"""

    if (
        not isinstance(claim, dict)
        or set(claim) != {"m", "s"}
        or not isinstance(claim["s"], list)
    ):
        return None
    spans = []
    for reference in claim["s"]:
        excerpt = isinstance(reference, dict)
        if excerpt and set(reference) != {"e", "q"}:
            return None
        if excerpt and not isinstance(reference["q"], str):
            return None
        handle = reference["e"] if excerpt else reference
        if type(handle) is not int or not 0 <= handle < len(sources):
            return None
        if excerpt != (handle in excerpt_handles):
            return None
        source = sources[handle]
        spans.append(
            {"evidence_id": source["evidence_id"],
             "quote": reference["q"] if excerpt else source["exact_text"]}
        )
    # m 為 null 時，直接把各段引文串成敘述。
    return {
        "meaning": " ".join(span["quote"] for span in spans)
        if claim["m"] is None
        else claim["m"],
        "source_spans": spans,
    }


def _unsupported_null_meaning(text: str, source_text: str) -> bool:
    """來源可以教 null，但未獲來源支持的空值字串不是學習內容。"""
    return (
        text.casefold() == "null"
        and re.search(
            r"(?<![A-Za-z0-9_])null(?![A-Za-z0-9_])", source_text, re.IGNORECASE
        )
        is None
    )


_CLAIM_PREFIX = re.compile(
    r"\S+\.(?:pdf|docx?|pptx?|txt|md)(?=\s|$)"
    r"|(?P<numbered>第\s*\d+\s*頁(?=\s|$)|\d+[.．、](?!\d)(?:\s*[（(][A-D][）)])?)"
    r"|(?:答案|答)\s*[:：]",
    re.IGNORECASE,
)


def _project_claim(
    claim: Any, evidence: dict[str, dict[str, Any]], *, excerpts=False, excerpt_evidence_ids=None
) -> dict[str, Any] | None:
    if not isinstance(claim, dict) or set(claim) != {"meaning", "source_spans"}:
        return None
    try:
        meaning = teaching_text(_text(claim["meaning"]))
        if not meaning:
            return None
    except ValueError:
        return None
    spans = claim["source_spans"]
    if not isinstance(spans, list) or not spans:
        return None
    sources = quoted_sources(spans, evidence, excerpts=excerpts, excerpt_evidence_ids=excerpt_evidence_ids)
    if sources is None:
        return None
    projected = []
    for span in spans:
        if span not in projected:
            projected.append(span)
    source_text = " ".join(span["quote"] for span in projected)
    normalized_source = " ".join(source_text.split())
    # _text 已合併換行，從模型原始輸出取回段落邊界。
    seen = set()
    paragraphs = []
    for paragraph in dict.fromkeys(re.split(r"\n\s*\n", claim["meaning"])):
        paragraph = teaching_text(" ".join(paragraph.split()))
        paragraph = re.sub(r"(?<![A-Za-z0-9_])\[S\d+\]\s*", "", paragraph)
        retained = []
        while marker := _CLAIM_PREFIX.match(paragraph):
            if marker["numbered"] and marker[0] in normalized_source:
                retained.append(marker[0])
            paragraph = paragraph[marker.end():].lstrip()
        sentences = []
        for sentence in re.split(r"(?<=[。！？])|(?<=[.!?])(?=\s)", paragraph):
            key = sentence.strip()
            if key and key not in seen:
                seen.add(key)
                sentences.append(sentence)
        paragraphs.extend(retained)
        if sentences:
            paragraphs.append("".join(sentences).strip())
    cleaned = " ".join(paragraphs)
    if cleaned and cleaned != meaning and preserves_literals(cleaned, sources):
        meaning = cleaned
        needs_literal_repair = False
    else:
        needs_literal_repair = not preserves_literals(meaning, sources)
    # 逐字稿不能以整段原文冒充整理結果；拒收後沿用既有待核對流程。
    if needs_literal_repair and (excerpts or teaching_text(source_text) != source_text):
        return None
    text = source_text if needs_literal_repair else meaning
    # 不把模型誤填的 JSON 空值字串當教材；來源真的討論 null 時仍可保留。
    if _unsupported_null_meaning(text, source_text):
        return None
    return {
        "text": text,
        "source_spans": projected,
        "projection": EXCERPT_PROJECTION if excerpts else (
            LITERAL_REPAIR if needs_literal_repair else LITERAL_PROJECTION
        ),
    }


def _apply_semantic_concepts(
    response, context, state, evidence, excerpt_handles, excerpt_evidence_ids,
):
    response_keys: set[str] = set()
    for proposal in response["concepts"]:
        if not isinstance(proposal, dict) or set(proposal) != {"k", "l", "a", "c"}:
            raise ValueError("SEMANTIC_OUTPUT_INVALID")
        key = proposal["k"]
        if (
            not isinstance(key, str)
            or _KEY.fullmatch(key) is None
            or key in response_keys
        ):
            raise ValueError("SEMANTIC_OUTPUT_INVALID")
        response_keys.add(key)
        label = _text(proposal["l"], maximum=MAX_CONCEPT_NAME_LENGTH)
        aliases = proposal["a"]
        if not isinstance(aliases, list):
            raise ValueError("SEMANTIC_OUTPUT_INVALID")
        aliases = sorted({_text(alias, maximum=MAX_CONCEPT_NAME_LENGTH) for alias in aliases} - {label})
        current = {"label": label, "aliases": aliases, "claims": []}
        state.concepts[key] = current
        if not isinstance(proposal["c"], list):
            raise ValueError("SEMANTIC_OUTPUT_INVALID")
        # 依 Claim 的標準化雜湊去重，保留每筆相異敘述的引用。
        claim_identities = set()
        for proposed_claim in proposal["c"]:
            expanded = _expand_claim(
                proposed_claim, context["evidence"], excerpt_handles=excerpt_handles
            )
            # 只要有一個引用使用 {e, q}，就用節錄投影規則核對整筆 Claim。
            claim = _project_claim(
                expanded,
                evidence,
                excerpts=expanded is not None and any(
                    isinstance(ref, dict) for ref in proposed_claim["s"]
                ),
                excerpt_evidence_ids=excerpt_evidence_ids,
            )
            if claim is None:
                state.rejected_claims += 1
                continue
            if claim["projection"] == LITERAL_REPAIR:
                state.literal_repairs += 1
            identity = canonical_sha256(claim)
            if identity not in claim_identities:
                current["claims"].append(claim)
                claim_identities.add(identity)
    return response_keys


def _validated_semantic_relation(
    relation, context, known_keys, allowed_evidence, all_sections,
):
    if not isinstance(relation, dict) or set(relation) != {
        "s",
        "t",
        "k",
        "r",
        "e",
        "c",
    }:
        raise ValueError("SEMANTIC_OUTPUT_INVALID")
    if (
        any(not isinstance(relation[key], str) for key in ("s", "t", "k"))
        or not isinstance(relation["e"], list)
        or any(
            type(ref) is not int or not 0 <= ref < len(context["evidence"])
            for ref in relation["e"]
        )
    ):
        return None
    refs = [context["evidence"][ref] for ref in relation["e"]]
    relation = {
        "source_concept": relation["s"],
        "target_concept": relation["t"],
        "type": relation["k"],
        "learner_reason": relation["r"],
        "evidence_refs": [item["evidence_id"] for item in refs],
        "context_refs": list(dict.fromkeys(item["section_id"] for item in refs)),
        "inference_basis": RELATION_BASIS.get(relation["k"]),
        "confidence": relation["c"],
    }
    # 理由過長等文字格式錯誤會讓整份回應失敗，錯誤會向上傳遞。
    reason = _text(relation["learner_reason"], maximum=MAX_RELATION_REASON_LENGTH)
    relation_type = relation["type"]
    evidence_refs = relation["evidence_refs"]
    context_refs = relation["context_refs"]
    confidence = relation["confidence"]
    if (
        relation["source_concept"] not in known_keys
        or relation["target_concept"] not in known_keys
        or relation["source_concept"] == relation["target_concept"]
    ):
        return None
    if relation_type not in RELATION_TYPES or reason.casefold() in _GENERIC_REASONS:
        return None
    if (
        not evidence_refs
        or len(evidence_refs) != len(set(evidence_refs))
        or not set(evidence_refs) <= allowed_evidence
    ):
        return None
    if any(reference not in all_sections for reference in context_refs):
        return None
    if (
        type(confidence) not in {int, float}
        or not math.isfinite(confidence)
        or not 0 <= confidence <= 1
    ):
        return None
    return relation


def _apply_semantic_relations(
    response, context, state, known_keys, allowed_evidence, all_sections,
):
    for relation in response["relations"]:
        relation = _validated_semantic_relation(
            relation, context, known_keys, allowed_evidence, all_sections
        )
        if relation is None:
            state.rejected_relations += 1
            continue
        state.relations.append(deepcopy(relation))


def apply_semantic_response(
    response: Any,
    *,
    context: dict[str, Any],
    bundle: dict[str, Any],
    state: SemanticState,
) -> None:
    """將有效的 Claim 與關係套入狀態。投影拒收時只略過當筆，回應格式或關係理由不合法時會拋出錯誤。"""

    if not isinstance(response, dict) or set(response) != {"concepts", "relations"}:
        raise ValueError("SEMANTIC_OUTPUT_INVALID")
    if not isinstance(response["concepts"], list) or not isinstance(
        response["relations"], list
    ):
        raise ValueError("SEMANTIC_OUTPUT_INVALID")
    non_content_ids = set(context.get("non_content_evidence_ids", []))
    excerpt_handles, excerpt_evidence_ids = spoken_handles_and_evidence_ids(context)
    evidence = {
        item["evidence_id"]: item
        for item in bundle["evidence"]
        if item["evidence_id"] not in non_content_ids
    }
    # 關係可引用本批任何有效 Evidence，不必先成為端點的 Claim。
    allowed_evidence = {
        ref for section in bundle["sections"] for ref in section["evidence_ids"]
        if ref in evidence
    } if response["relations"] else set()
    all_sections = {section["section_id"] for section in context["sections"]}
    known_keys = _apply_semantic_concepts(
        response, context, state, evidence, excerpt_handles, excerpt_evidence_ids
    )
    _apply_semantic_relations(
        response, context, state, known_keys, allowed_evidence, all_sections
    )
