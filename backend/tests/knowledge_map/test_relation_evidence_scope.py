"""關係證據以實際 request 為邊界，不要求先附屬於端點 Claim。

對象：knowledge_map.semantic_projection 的關係證據投影及 structure_rules 的關係驗證。
環境：不需資料庫。
"""

from copy import deepcopy

import pytest

from knowledge_map.semantic_projection import (
    SemanticState,
    apply_semantic_response,
    build_semantic_bundles,
    semantic_request,
)
from knowledge_map.structure import build_document_context, validate_knowledge_structure
from knowledge_map.structure_rules import _id, _revision
from backend.tests.structure_fixtures import build_knowledge_structure
from backend.tests.structure_fixtures import (
    _block,
    _page,
    RUN_ID,
    PRODUCED_AT,
    MODEL_REVISION,
)


def _case():
    context = build_document_context(
        [
            _page(
                1,
                [
                    _block(1, 0, "heading", "Queue"),
                    _block(1, 1, "paragraph", "A queue removes the earliest item."),
                ],
            ),
            _page(
                2,
                [
                    _block(2, 0, "heading", "Stack"),
                    _block(2, 1, "paragraph", "A stack removes the latest item."),
                ],
            ),
            _page(
                3,
                [
                    _block(3, 0, "heading", "Removal order comparison"),
                    _block(
                        3,
                        1,
                        "paragraph",
                        "Queue and Stack differ in removal order: earliest versus latest.",
                    ),
                ],
            ),
            _page(
                4,
                [
                    _block(4, 0, "heading", "Earlier source"),
                    _block(
                        4,
                        1,
                        "paragraph",
                        "The saved comparison also distinguishes earliest from latest.",
                    ),
                ],
            ),
        ],
        page_count=4,
    )
    state = SemanticState()
    bundle = next(
        build_semantic_bundles(
            context,
            fits=lambda request: sum(len(s["evidence"]) for s in request["sections"])
            <= 6,
        )
    )
    # E1=1、E2=3、E3=5；E4=7 存在於文件，卻未在本次 bundle 中。
    response = {
        "concepts": [
            {"k": "queue", "l": "Queue", "a": [], "c": [{"m": None, "s": [1]}]},
            {"k": "stack", "l": "Stack", "a": [], "c": [{"m": None, "s": [3]}]},
        ],
        "relations": [
            {
                "s": "queue",
                "t": "stack",
                "k": "contrast",
                "r": "Their removal order differs: earliest versus latest.",
                "e": [5],
                "c": 0.9,
            }
        ],
    }
    return context, bundle, state, response


def _document(context, state):
    return build_knowledge_structure(
        context,
        state,
        source_sha256="1" * 64,
        run_id=RUN_ID,
        produced_at=PRODUCED_AT,
        runtime_lock_sha256="0" * 64,
        model_id="synthetic-test",
        model_revision=MODEL_REVISION,
        semantic_calls=1,
        ocr_calls=0,
    )


@pytest.mark.parametrize(
    "refs", [[5], [1, 3]], ids=["relation-specific", "endpoint-claims"]
)
def test_relation_evidence_survives_projection_and_canonical_validation(refs):
    context, bundle, state, response = _case()
    response["relations"][0]["e"] = refs
    apply_semantic_response(response, context=context, bundle=bundle, state=state)
    assert state.rejected_relations == 0
    document = _document(context, state)
    assert validate_knowledge_structure(document)
    assert len(document["relations"]) == 1
    relation = document["relations"][0]
    assert relation["evidence_refs"] == [
        context["evidence"][i]["evidence_id"] for i in refs
    ]
    assert relation["context_refs"] == list(
        dict.fromkeys(context["evidence"][i]["section_id"] for i in refs)
    )
    if refs == [5]:
        assert relation["evidence_refs"][0] not in {
            ref for concept in document["concepts"] for ref in concept["evidence_refs"]
        }
        assert relation["context_refs"][0] not in {
            ref for concept in document["concepts"] for ref in concept["section_ids"]
        }


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("e", [7]),
        ("e", [999]),
        ("e", [-1]),
        ("e", [True]),
        ("e", ["5"]),
        ("e", []),
        ("e", [5, 5]),
        ("s", "missing"),
        ("t", "missing"),
        ("t", "queue"),
        ("k", "related_to"),
        ("r", "related"),
        ("c", -0.1),
        ("c", 1.1),
        ("c", True),
        ("c", "0.9"),
        ("c", float("nan")),
    ],
)
def test_invalid_relation_is_rejected_without_losing_valid_sibling(field, value):
    context, bundle, state, response = _case()
    invalid = deepcopy(response["relations"][0])
    invalid[field] = value
    response["relations"].append(invalid)
    apply_semantic_response(response, context=context, bundle=bundle, state=state)
    assert len(state.relations) == 1
    assert state.rejected_relations == 1
    if field == "e" and value == [7]:
        document = _document(context, state)
        (relation,) = document["relations"]
        assert relation["evidence_refs"] == [context["evidence"][5]["evidence_id"]]
        assert document["metrics"]["rejected_relations"] == 1


def test_non_content_evidence_removed_by_bundler_cannot_support_relation():
    context, _, state, response = _case()
    context["non_content_evidence_ids"] = [context["evidence"][5]["evidence_id"]]
    bundle = next(build_semantic_bundles(context, fits=lambda request: True))
    assert 5 not in {
        row[0]
        for s in semantic_request(context, bundle)["sections"]
        for row in s["evidence"]
    }
    apply_semantic_response(response, context=context, bundle=bundle, state=state)
    assert state.relations == []
    assert state.rejected_relations == 1


def test_unknown_canonical_section_is_rejected_during_projection():
    context, bundle, state, response = _case()
    context["evidence"][5]["section_id"] = "unknown-section"
    apply_semantic_response(response, context=context, bundle=bundle, state=state)
    assert state.relations == []
    assert state.rejected_relations == 1


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("inference_basis", "dependency"),
        ("type", "unsupported"),
        ("learner_reason", "related"),
        ("confidence", 1.1),
        ("evidence_refs", ["unknown-evidence"]),
        ("context_refs", ["unknown-section"]),
        ("context_refs", "endpoint-section"),
        ("evidence_refs", "duplicate"),
        ("context_refs", "duplicate"),
        ("source_concept_id", "unknown-concept"),
        ("target_concept_id", "self"),
    ],
)
def test_canonical_relation_safeguards_remain_enforced(field, value):
    context, bundle, state, response = _case()
    apply_semantic_response(response, context=context, bundle=bundle, state=state)
    document = _document(context, state)
    relation = document["relations"][0]
    if value == "duplicate":
        value = relation[field] * 2
    elif value == "self":
        value = relation["source_concept_id"]
    elif value == "endpoint-section":
        value = [document["concepts"][0]["section_ids"][0]]
    relation[field] = value
    relation["relation_id"] = _id(
        "relation", {k: v for k, v in relation.items() if k != "relation_id"}
    )
    document["revision"] = _revision(document)
    assert not validate_knowledge_structure(document)
