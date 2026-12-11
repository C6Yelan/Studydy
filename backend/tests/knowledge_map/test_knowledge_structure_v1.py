"""驗證 knowledge_map.structure 的建立、驗證與發布契約。

測試情境：
- 材料分段和切片保留原始證據，跳過的頁面不應被接成同一段。
- 投影逐項修正引文、技術字面與關係，發布須符合來源綁定契約。
環境：不需資料庫。
"""

from backend.tests.structure_fixtures import (
    MODEL_REVISION,
    PRODUCED_AT,
    RUN_ID,
    _block,
    _page,
    build_knowledge_structure,
)
from copy import deepcopy
import pytest

from knowledge_map.structure import (
    SemanticState,
    _revision,
    apply_semantic_response as apply_wire_response,
    build_document_context,
    build_knowledge_structure_view,
    build_semantic_bundles,
    semantic_request,
    semantic_response_schema,
    validate_knowledge_structure,
    validate_structure_draft,
)
from knowledge_map.semantic_projection import _project_claim
from content_identity import canonical_sha256


@pytest.fixture
def stack_structure_input():
    context = build_document_context(
        [_page(1, [_block(1, 0, "paragraph", "A stack uses LIFO.")])], page_count=1
    )
    arguments = dict(
        source_sha256="1" * 64,
        run_id=RUN_ID,
        produced_at=PRODUCED_AT,
        runtime_lock_sha256="0" * 64,
        model_id="google/gemma-4-31B-it-qat-w4a16-ct",
        model_revision=MODEL_REVISION,
        semantic_calls=1,
        ocr_calls=0,
    )
    return context, SemanticState(), arguments


def test_only_bound_v1_is_a_publishable_structure(stack_structure_input):
    from knowledge_map.structure import (
        build_structure_draft,
        finalize_knowledge_structure,
    )

    context, state, arguments = stack_structure_input
    draft = build_structure_draft(context, state, **arguments)
    assert "schema" not in draft and "revision" not in draft
    assert not validate_knowledge_structure(draft)
    invalid_draft = deepcopy(draft)
    invalid_draft["run_id"] = 0
    assert not validate_structure_draft(invalid_draft)
    final = build_knowledge_structure(context, state, **arguments)
    assert final["schema"] == "knowledge-structure/v1" and "source_sha256" not in final
    invalid_final = deepcopy(final)
    invalid_final["run_id"] = 0
    invalid_final["revision"] = _revision(invalid_final)
    assert not validate_knowledge_structure(invalid_final)
    assert finalize_knowledge_structure(draft, final["input_binding"]) == final
    mismatch = deepcopy(final["input_binding"])
    mismatch["source_set_digest"] = "2" * 64
    with pytest.raises(ValueError, match="KNOWLEDGE_STRUCTURE_INVALID"):
        finalize_knowledge_structure(draft, mismatch)


def test_non_object_document_tree_section_is_rejected(stack_structure_input):
    context, state, arguments = stack_structure_input
    document = build_knowledge_structure(context, state, **arguments)
    document["document_tree"]["sections"] = [None]
    document["revision"] = _revision(document)
    assert validate_knowledge_structure(document) is False


def _compact_response(response, context):
    handles = {
        item["evidence_id"]: index for index, item in enumerate(context["evidence"])
    }

    def span(reference):
        handle = handles[reference["evidence_id"]]
        text = context["evidence"][handle]["exact_text"]
        return handle if reference["quote"] in text else len(context["evidence"])

    return {
        "concepts": [
            {
                "k": concept["key"],
                "l": concept["label"],
                "a": concept["aliases"],
                "c": [
                    {
                        "m": claim["meaning"],
                        "s": [span(ref) for ref in claim["source_spans"]],
                    }
                    for claim in concept["claims"]
                ],
            }
            for concept in response["concepts"]
        ],
        "relations": [
            {
                "s": relation["source_concept"],
                "t": relation["target_concept"],
                "k": relation["type"],
                "r": relation["learner_reason"],
                "e": [handles[ref] for ref in relation["evidence_refs"]],
                "c": relation["confidence"],
            }
            for relation in response["relations"]
        ],
    }


def apply_semantic_response(response, *, context, bundle, state):
    apply_wire_response(
        _compact_response(response, context),
        context=context,
        bundle=bundle,
        state=state,
    )


def _bundles(context, maximum_evidence=1000):
    return list(
        build_semantic_bundles(
            context,
            fits=lambda request: sum(
                len(section["evidence"]) for section in request["sections"]
            )
            <= maximum_evidence,
        )
    )


def _context() -> dict:
    return build_document_context(
        [
            _page(
                1,
                [
                    _block(1, 0, "heading", "Pointers"),
                    _block(
                        1, 1, "paragraph", "The null character is written as '\\0'."
                    ),
                ],
            ),
            _page(
                2,
                [
                    _block(
                        2,
                        0,
                        "paragraph",
                        "A pointer declaration can be written as int *value;",
                    )
                ],
            ),
            _page(
                3,
                [
                    _block(3, 0, "heading", "Arrays"),
                    _block(
                        3,
                        1,
                        "paragraph",
                        "An array stores 8 values in contiguous memory.",
                    ),
                ],
            ),
        ],
        page_count=3,
    )


def _response(context: dict) -> dict:
    evidence = context["evidence"]
    return {
        "concepts": [
            {
                "key": "pointer",
                "label": "Pointer",
                "aliases": ["指標"],
                "claims": [
                    {
                        "meaning": 'The null character is written as "\\0".',
                        "source_spans": [
                            {
                                "evidence_id": evidence[1]["evidence_id"],
                                "quote": "The null character is written as '\\0'.",
                            }
                        ],
                    },
                    {
                        "meaning": "int value declares a pointer",
                        "source_spans": [
                            {
                                "evidence_id": evidence[2]["evidence_id"],
                                "quote": "int *value;",
                            }
                        ],
                    },
                    {
                        "meaning": "unsupported sibling",
                        "source_spans": [
                            {
                                "evidence_id": evidence[2]["evidence_id"],
                                "quote": "not in source",
                            }
                        ],
                    },
                ],
            },
            {
                "key": "array",
                "label": "Array",
                "aliases": [],
                "claims": [
                    {
                        "meaning": "An array stores 8 values in contiguous memory.",
                        "source_spans": [
                            {
                                "evidence_id": evidence[4]["evidence_id"],
                                "quote": evidence[4]["exact_text"],
                            }
                        ],
                    }
                ],
            },
        ],
        "relations": [
            {
                "source_concept": "pointer",
                "target_concept": "array",
                "type": "prerequisite",
                "learner_reason": "Pointer addressing is required before pointer-based array traversal.",
                "evidence_refs": [
                    evidence[2]["evidence_id"],
                    evidence[4]["evidence_id"],
                ],
                "context_refs": [
                    context["sections"][0]["section_id"],
                    context["sections"][1]["section_id"],
                ],
                "inference_basis": "dependency",
                "confidence": 0.82,
            }
        ],
    }


def test_material_context_bundles_sections_without_page_envelopes():
    context = _context()
    assert [section["title"] for section in context["sections"]] == [
        "Pointers",
        "Arrays",
    ]
    assert all(
        "previous_page" not in str(item) and "next_page" not in str(item)
        for item in context["evidence"]
    )
    assert len(_bundles(context)) == 1
    split = _bundles(context, maximum_evidence=3)
    assert [item["evidence_id"] for bundle in split for item in bundle["evidence"]] == [
        item["evidence_id"] for item in context["evidence"]
    ]


def test_oversized_single_section_splits_by_actual_slice_without_dropping_evidence():
    page = _page(
        1,
        [
            _block(1, order, "paragraph", f"Evidence {order} " + "x" * 320)
            for order in range(30)
        ],
    )
    context = build_document_context([page], page_count=1)
    bundles = _bundles(context, maximum_evidence=5)
    assert len(bundles) > 1
    assert [
        item["evidence_id"] for bundle in bundles for item in bundle["evidence"]
    ] == [item["evidence_id"] for item in context["evidence"]]
    assert all(
        bundle["sections"][0]["evidence_ids"]
        == [item["evidence_id"] for item in bundle["evidence"]]
        for bundle in bundles
    )


def test_excluded_page_gap_breaks_section_instead_of_guessing_continuation():
    context = build_document_context(
        [
            _page(
                1,
                [
                    _block(1, 0, "heading", "First"),
                    _block(1, 1, "paragraph", "First content"),
                ],
            ),
            _page(3, [_block(3, 0, "paragraph", "Content after excluded page")]),
        ],
        page_count=3,
        excluded_pages=[{"page": 2}],
    )
    assert [section["title"] for section in context["sections"]] == [
        "First",
        "教材開頭",
    ]
    assert context["evidence"][-1]["section_id"] == context["sections"][1]["section_id"]


def test_projection_repairs_only_technical_claim_and_keeps_valid_sibling():
    context = _context()
    state = SemanticState()
    bundle = _bundles(context)[0]
    apply_semantic_response(
        _response(context), context=context, bundle=bundle, state=state
    )
    claims = state.concepts["pointer"]["claims"]
    assert [claim["text"] for claim in claims] == [
        "The null character is written as '\\0'.",
        "A pointer declaration can be written as int *value;",
    ]
    assert claims[0]["projection"] == "source_literal_repair"
    assert state.rejected_claims == 1
    assert state.literal_repairs == 2


@pytest.mark.parametrize(
    ("source", "meaning"),
    [
        ("The terminator is '\\0'.", 'The terminator is "\\0".'),
        ("Use the character literal 'x'.", 'Use the character literal "x".'),
        ("The condition is a <= b.", "The condition is a < b."),
        ("Compute a + b.", "Compute a - b."),
        ("The answer is 42.", "The answer is 43."),
        ("The mass is 5 kg.", "The mass is 5 g."),
        ("Speed is 12 m/s.", "Speed is 12 km/h."),
        ("Declare const char *value;", "Declare a character pointer."),
        ("Energy follows E = mc^2.", "Energy follows mass equivalence."),
    ],
)
def test_every_required_technical_literal_uses_source_bound_text(source, meaning):
    evidence_id = "evidence:sha256:" + "f" * 64
    projected = _project_claim(
        {
            "meaning": meaning,
            "source_spans": [{"evidence_id": evidence_id, "quote": source}],
        },
        {evidence_id: {"exact_text": source}},
    )
    assert projected == {
        "text": source,
        "source_spans": [{"evidence_id": evidence_id, "quote": source}],
        "projection": "source_literal_repair",
    }


def test_partial_quote_cannot_replace_complete_meaning():
    """引用必須是完整支持單位，不能用缺少數值的片段修復意思。"""
    source = {"exact_text": "The threshold is -7."}
    for meaning in ["The threshold is -7.", "The threshold is"]:
        assert (
            _project_claim(
                {
                    "meaning": meaning,
                    "source_spans": [
                        {"evidence_id": "e1", "quote": "The threshold is"}
                    ],
                },
                {"e1": source},
            )
            is None
        )


@pytest.mark.parametrize(
    "source,meaning,expected",
    [
        ("Previous reference and return destination", "null", None),
        ("The interval is -7.", "null", "The interval is -7."),
        ("A nullable value is permitted.", "null", None),
        ("Use null when no value exists.", "null", "null"),
        ("Use NULL for the sentinel.", "NULL", "NULL"),
    ],
)
def test_null_placeholder_rejection_preserves_source_literals(
    source, meaning, expected
):
    result = _project_claim(
        {"meaning": meaning, "source_spans": [{"evidence_id": "e1", "quote": source}]},
        {"e1": {"exact_text": source}},
    )
    assert (result["text"] if result is not None else None) == expected


@pytest.mark.parametrize("source,target", [("array", "pointer"), ("pointer", "array")])
def test_relations_keep_endpoint_order_and_only_prerequisite_orders_path(
    source, target
):
    context = _context()
    state = SemanticState()
    bundle = _bundles(context)[0]
    response = _response(context)
    response["relations"].append(
        {
            **deepcopy(response["relations"][0]),
            "source_concept": source,
            "target_concept": target,
            "type": "contrast",
            "learner_reason": (
                "The former stores contiguous values; the latter stores an address."
                if source == "array"
                else "The former stores an address; the latter stores contiguous values."
            ),
            "inference_basis": "comparison",
        }
    )
    comparison = deepcopy(response["relations"][-1])
    reverse = deepcopy(comparison)
    reverse["source_concept"], reverse["target_concept"] = target, source
    response["relations"].append(reverse)
    apply_semantic_response(response, context=context, bundle=bundle, state=state)
    structure = build_knowledge_structure(
        context,
        state,
        source_sha256="1" * 64,
        run_id=RUN_ID,
        produced_at=PRODUCED_AT,
        runtime_lock_sha256=canonical_sha256({"runtime": 1}),
        model_id="google/gemma-4-31B-it-qat-w4a16-ct",
        model_revision=MODEL_REVISION,
        semantic_calls=1,
        ocr_calls=0,
    )
    assert validate_knowledge_structure(structure)
    assert [relation["type"] for relation in structure["relations"]] == [
        "prerequisite",
        "contrast",
    ]
    labels = {
        concept["concept_id"]: concept["label"] for concept in structure["concepts"]
    }
    contrast = structure["relations"][1]
    assert labels[contrast["source_concept_id"]] == source.title()
    assert labels[contrast["target_concept_id"]] == target.title()
    assert contrast["learner_reason"] == comparison["learner_reason"]
    assert [
        labels[step["concept_id"]] for step in structure["initial_learning_path"]
    ] == ["Pointer", "Array"]
    view = build_knowledge_structure_view(structure)
    # 公開 view schema／resolver 由 owned runtime projection 加入。
    assert "schema" not in view
    assert view["concepts"][0]["claims"][0]["evidence"][0]["page"] == 1


def test_reverse_prerequisite_cycle_never_publishes():
    context = _context()
    state = SemanticState()
    bundle = _bundles(context)[0]
    response = _response(context)
    reverse = deepcopy(response["relations"][0])
    reverse["source_concept"], reverse["target_concept"] = "array", "pointer"
    response["relations"].append(reverse)
    apply_semantic_response(response, context=context, bundle=bundle, state=state)
    structure = build_knowledge_structure(
        context,
        state,
        source_sha256="1" * 64,
        run_id=RUN_ID,
        produced_at=PRODUCED_AT,
        runtime_lock_sha256="a" * 64,
        model_id="google/gemma-4-31B-it-qat-w4a16-ct",
        model_revision=MODEL_REVISION,
        semantic_calls=1,
        ocr_calls=0,
    )
    assert [relation["type"] for relation in structure["relations"]] == ["prerequisite"]
    assert structure["metrics"]["rejected_relations"] == 1


def test_three_node_cycle_is_rejected_during_generation_and_canonical_read():
    from backend.tests.consolidation_test_support import document
    from knowledge_map.structure_rules import _id, RELATION_PRIORITY

    structure = document(
        relations=[
            {
                "s": str(source),
                "t": str(target),
                "k": "prerequisite",
                "r": "先完成此步驟才可進行下一步。",
                "e": [source, target],
                "c": 0.8,
            }
            for source, target in [(0, 1), (1, 2), (2, 0)]
        ]
    )
    assert validate_knowledge_structure(structure)
    assert len(structure["relations"]) == 2
    assert structure["metrics"]["rejected_relations"] == 1
    row = deepcopy(structure["relations"][0])
    row.update(
        source_concept_id=structure["concepts"][2]["concept_id"],
        target_concept_id=structure["concepts"][0]["concept_id"],
    )
    row["relation_id"] = _id(
        "relation", {key: value for key, value in row.items() if key != "relation_id"}
    )
    structure["relations"].append(row)
    structure["relations"].sort(
        key=lambda r: (
            RELATION_PRIORITY[r["type"]],
            r["source_concept_id"],
            r["target_concept_id"],
            r["relation_id"],
        )
    )
    structure["revision"] = _revision(structure)
    assert not validate_knowledge_structure(structure)


def test_cross_section_concept_has_one_primary_tree_placement_and_zero_prerequisite_path_is_complete():
    context = _context()
    state = SemanticState()
    bundle = _bundles(context)[0]
    response = _response(context)
    response["concepts"][0]["claims"].append(
        {
            "meaning": context["evidence"][4]["exact_text"],
            "source_spans": [
                {
                    "evidence_id": context["evidence"][4]["evidence_id"],
                    "quote": context["evidence"][4]["exact_text"],
                }
            ],
        }
    )
    response["relations"] = [
        {
            **response["relations"][0],
            "type": "application",
            "inference_basis": "usage",
            "learner_reason": "Pointer addressing is applied when traversing array storage.",
        }
    ]
    apply_semantic_response(response, context=context, bundle=bundle, state=state)
    structure = build_knowledge_structure(
        context,
        state,
        source_sha256="1" * 64,
        run_id=RUN_ID,
        produced_at=PRODUCED_AT,
        runtime_lock_sha256="a" * 64,
        model_id="google/gemma-4-31B-it-qat-w4a16-ct",
        model_revision=MODEL_REVISION,
        semantic_calls=1,
        ocr_calls=0,
    )
    tree_ids = [
        concept_id
        for section in structure["document_tree"]["sections"]
        for concept_id in section["concept_ids"]
    ]
    assert len(tree_ids) == len(set(tree_ids)) == len(structure["concepts"])
    assert [step["concept_id"] for step in structure["initial_learning_path"]] == [
        concept["concept_id"] for concept in structure["concepts"]
    ]


def test_identical_content_under_different_model_keys_has_one_canonical_node():
    context = _context()
    state = SemanticState()
    apply_wire_response(
        {
            "concepts": [
                {"k": key, "l": "Pointer", "a": [], "c": [{"m": None, "s": [1]}]}
                for key in ("first", "duplicate")
            ],
            "relations": [],
        },
        context=context,
        bundle=_bundles(context)[0],
        state=state,
    )
    document = build_knowledge_structure(
        context,
        state,
        source_sha256="1" * 64,
        run_id=RUN_ID,
        produced_at=PRODUCED_AT,
        runtime_lock_sha256="a" * 64,
        model_id="google/gemma-4-31B-it-qat-w4a16-ct",
        model_revision=MODEL_REVISION,
        semantic_calls=1,
        ocr_calls=0,
    )
    assert validate_knowledge_structure(document)
    assert len(document["concepts"]) == 1


def test_source_review_notice_stays_reviewable_without_rejecting_valid_structure():
    context = build_document_context(
        [_page(1, [_block(1, 0, "paragraph", "A stack follows LIFO order.")])],
        page_count=1,
    )
    state = SemanticState(source_review_required=True)
    apply_wire_response(
        {
            "concepts": [
                {"k": "stack", "l": "Stack", "a": [], "c": [{"m": None, "s": [0]}]}
            ],
            "relations": [],
        },
        context=context,
        bundle=_bundles(context)[0],
        state=state,
    )
    document = build_knowledge_structure(
        context,
        state,
        source_sha256="1" * 64,
        run_id=RUN_ID,
        produced_at=PRODUCED_AT,
        runtime_lock_sha256="a" * 64,
        model_id="google/gemma-4-31B-it-qat-w4a16-ct",
        model_revision=MODEL_REVISION,
        semantic_calls=1,
        ocr_calls=0,
    )
    assert document["status"] == {
        "processing": "partial",
        "quality": "needs_review",
        "decision": "review",
        "reason_codes": ["SOURCE_REVIEW_SUGGESTED"],
    }
    assert validate_knowledge_structure(document)
    tampered = deepcopy(document)
    tampered["status"]["quality"] = "accepted"
    tampered["revision"] = _revision(tampered)
    assert not validate_knowledge_structure(tampered)


def test_runtime_timings_do_not_change_content_revision():
    context = _context()
    state = SemanticState()
    bundle = _bundles(context)[0]
    apply_semantic_response(
        _response(context), context=context, bundle=bundle, state=state
    )
    arguments = {
        "source_sha256": "1" * 64,
        "run_id": RUN_ID,
        "produced_at": PRODUCED_AT,
        "runtime_lock_sha256": "a" * 64,
        "model_id": "google/gemma-4-31B-it-qat-w4a16-ct",
        "model_revision": MODEL_REVISION,
        "semantic_calls": 1,
        "ocr_calls": 0,
    }
    fast = build_knowledge_structure(
        context, state, evidence_duration_ms=10, semantic_duration_ms=20, **arguments
    )
    slow = build_knowledge_structure(
        context, state, evidence_duration_ms=100, semantic_duration_ms=200, **arguments
    )
    assert fast["revision"] == slow["revision"]
    assert fast["metrics"] != slow["metrics"]
    for field, value in [
        ("model_id", "example/other-model"),
        ("model_revision", "a" * 40),
    ]:
        tampered = deepcopy(fast)
        tampered["provenance"][field] = value
        # 改變 provenance 不得沿用原 revision；合法模型身分由執行快照另行核對。
        assert not validate_knowledge_structure(tampered)
        changed = build_knowledge_structure(
            context, state, **{**arguments, field: value}
        )
        assert (
            validate_knowledge_structure(changed)
            and changed["revision"] != fast["revision"]
        )
    tampered = deepcopy(fast)
    tampered["evidence"][0]["exact_text"] += " changed"
    tampered["revision"] = _revision(tampered)
    assert not validate_knowledge_structure(tampered)
    tampered = deepcopy(fast)
    tampered["initial_learning_path"].reverse()
    tampered["revision"] = _revision(tampered)
    assert not validate_knowledge_structure(tampered)


def test_material_source_identity_mismatch_is_rejected_before_publication():
    context = _context()
    state = SemanticState()
    bundle = _bundles(context)[0]
    apply_semantic_response(
        _response(context), context=context, bundle=bundle, state=state
    )
    with pytest.raises(ValueError, match="MATERIAL_IDENTITY_INVALID"):
        build_knowledge_structure(
            context,
            state,
            source_sha256="2" * 64,
            run_id=RUN_ID,
            produced_at=PRODUCED_AT,
            runtime_lock_sha256="a" * 64,
            model_id="google/gemma-4-31B-it-qat-w4a16-ct",
            model_revision=MODEL_REVISION,
            semantic_calls=1,
            ocr_calls=0,
        )


def test_compact_wire_keeps_all_source_text_without_canonical_metadata():
    context = _context()
    request = semantic_request(context, _bundles(context)[0])
    rows = [row for section in request["sections"] for row in section["evidence"]]
    assert [row[0] for row in rows] == list(range(len(context["evidence"])))
    assert [row[3] for row in rows] == [
        item["exact_text"] for item in context["evidence"]
    ]
    assert "sha256" not in str(request)
    assert set(request) == {"sections"}
    assert set(semantic_response_schema([0])["properties"]) == {"concepts", "relations"}


@pytest.mark.parametrize(
    "relation_type, expected_basis",
    [
        pytest.param("prerequisite", "dependency", id="prerequisite"),
        pytest.param("part_of", "composition", id="part_of"),
        pytest.param("application", "usage", id="application"),
        pytest.param("example", "instantiation", id="example"),
        pytest.param("contrast", "comparison", id="contrast"),
    ],
)
def test_compact_wire_reconstructs_relation_basis_and_canonical_support(
    relation_type, expected_basis
):
    context = _context()
    wire = _compact_response(_response(context), context)
    wire["relations"][0]["k"] = relation_type
    state = SemanticState()
    apply_wire_response(wire, context=context, bundle=_bundles(context)[0], state=state)
    relation = state.relations[0]
    assert relation["type"] == relation_type
    assert relation["inference_basis"] == expected_basis
    assert relation["evidence_refs"] == [
        context["evidence"][i]["evidence_id"] for i in (2, 4)
    ]
    assert relation["context_refs"] == [
        section["section_id"] for section in context["sections"]
    ]


def test_whole_units_preserve_unicode_literals_and_reject_offsets_or_unseen_evidence():
    text = "中文😀 '\\0' a <= b 5 kg"
    context = build_document_context(
        [
            _page(
                1,
                [
                    _block(1, 0, "paragraph", text),
                    _block(1, 1, "paragraph", "unseen"),
                ],
            )
        ],
        page_count=1,
    )
    bundle = {"sections": context["sections"], "evidence": context["evidence"][:1]}
    state = SemanticState()
    apply_wire_response(
        {
            "concepts": [
                {
                    "k": "c0",
                    "l": "Literal",
                    "a": [],
                    "c": [
                        {"m": None, "s": [0]},
                        {"m": None, "s": [[0, 2, 3]]},
                        {"m": None, "s": [99]},
                        {"m": None, "s": [1]},
                        {"m": None, "s": [True]},
                    ],
                }
            ],
            "relations": [],
        },
        context=context,
        bundle=bundle,
        state=state,
    )
    assert [claim["text"] for claim in state.concepts["c0"]["claims"]] == [text]
    assert state.rejected_claims == 4


def test_token_packing_bounds_probes_and_preserves_long_document_order():
    context = build_document_context(
        [
            _page(1, [_block(1, i, "paragraph", f"Fact {i}.") for i in range(1000)]),
        ],
        page_count=1,
    )
    sizes = []

    def fits(request):
        count = sum(len(section["evidence"]) for section in request["sections"])
        sizes.append(count)
        return count <= 10

    bundles = list(build_semantic_bundles(context, fits=fits))
    assert max(sizes) <= 16
    assert [e["evidence_id"] for b in bundles for e in b["evidence"]] == [
        e["evidence_id"] for e in context["evidence"]
    ]


@pytest.mark.parametrize(
    "heading",
    [
        "A short navigation title\n" + ("Long original heading content " * 50),
        "LongSingleLineHeading" * 80,
    ],
)
def test_long_heading_uses_bounded_label_without_changing_evidence(heading):
    block = _block(1, 0, "heading", heading)
    original = deepcopy(block)
    context = build_document_context(
        [
            _page(
                1,
                [
                    block,
                    _block(1, 1, "paragraph", "The full source remains available."),
                ],
            )
        ],
        page_count=1,
    )
    section = context["sections"][0]
    evidence = context["evidence"][0]
    assert 0 < len(section["title"]) <= 512
    assert section["heading_evidence_id"] == original["evidence_id"]
    assert (
        evidence["exact_text"] == heading
        and evidence["evidence_id"] == original["evidence_id"]
    )
    assert evidence["source_locator"] == original["locator"] and block == original
    if "\n" in heading:
        assert section["title"] == "A short navigation title"
    else:
        assert section["title"].endswith("…")


def test_long_heading_survives_final_structure_validation():
    heading = "Full source heading content " * 60
    context = build_document_context(
        [
            _page(
                1,
                [
                    _block(1, 0, "heading", heading),
                    _block(1, 1, "paragraph", "A stack follows LIFO order."),
                ],
            )
        ],
        page_count=1,
    )
    state = SemanticState()
    apply_wire_response(
        {
            "concepts": [
                {"k": "stack", "l": "Stack", "a": [], "c": [{"m": None, "s": [1]}]}
            ],
            "relations": [],
        },
        context=context,
        bundle=_bundles(context)[0],
        state=state,
    )
    document = build_knowledge_structure(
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
    assert validate_knowledge_structure(document)
    assert document["evidence"][0]["exact_text"] == heading
    assert (
        document["document_tree"]["sections"][0]["heading_evidence_id"]
        == context["evidence"][0]["evidence_id"]
    )


def test_newly_available_prerequisite_target_uses_original_document_priority():
    from knowledge_map.structure_rules import _path

    concepts = [{"concept_id": identity} for identity in ("a", "b", "c", "d")]
    relations = [
        {"type": "prerequisite", "source_concept_id": source, "target_concept_id": "a"}
        for source in ("b", "c")
    ]
    path = _path(concepts, relations)
    # a 解鎖後應回到文件順序，不排在已等待的 d 後面。
    assert [step["concept_id"] for step in path] == ["b", "c", "a", "d"]
    assert [step["reason"] for step in path] == [
        "document_order",
        "document_order",
        "prerequisite",
        "document_order",
    ]


@pytest.mark.parametrize("label_kind", ["paragraph", "heading"])
def test_slide_production_labels_are_filtered_before_semantics_without_changing_evidence(
    label_kind,
):
    label = "[GPT] [DCOURSE] ｜ 原創數值／情境示例，非模型實測"
    body = "[GPT] [DCOURSE] ｜ 重試上限為 8 次。"
    context = build_document_context(
        [
            _page(
                1,
                [
                    _block(1, 0, label_kind, label),
                    _block(1, 1, "paragraph", body),
                    _block(1, 2, "paragraph", "GPT 是模型名稱，DCOURSE 是課程代號。"),
                ],
            )
        ],
        page_count=1,
    )
    bundle = next(build_semantic_bundles(context, fits=lambda _: True))
    request = semantic_request(context, bundle)
    rows = [row for section in request["sections"] for row in section["evidence"]]
    assert [row[3] for row in rows] == [
        "重試上限為 8 次。",
        "GPT 是模型名稱，DCOURSE 是課程代號。",
    ]
    assert all("[GPT]" not in section["title"] for section in request["sections"])
    assert [e["exact_text"] for e in context["evidence"]][:2] == [label, body]
    source = context["evidence"][1]
    claim = _project_claim(
        {
            "meaning": body,
            "source_spans": [
                {"evidence_id": source["evidence_id"], "quote": body},
            ],
        },
        {source["evidence_id"]: source},
    )
    assert claim["text"] == "重試上限為 8 次。"
    assert claim["source_spans"][0]["quote"] == body


def test_slide_label_literal_failure_is_not_published_as_an_invalid_cleaned_repair():
    source = {
        "evidence_id": "original",
        "exact_text": "[GPT] [DCOURSE] ｜ 重試上限為 8 次。",
        "kind": "paragraph",
    }
    assert (
        _project_claim(
            {
                "meaning": "重試上限。",
                "source_spans": [
                    {"evidence_id": "original", "quote": source["exact_text"]},
                ],
            },
            {"original": source},
        )
        is None
    )
