"""為 runtime.sources.source_revisions 測試準備可發布的來源版本。

主要內容：
- 產生合成 PDF，建立來源集合和正式處理工作。
- 以受控模型完成發布，供不同測試從已知舊版開始。
環境：版本與工作 fixture 需隔離 PostgreSQL，PDF 及模型回應生成不需資料庫。
"""

from copy import deepcopy
from uuid import uuid4

import pymupdf
import pytest

from runtime.infra.material_runtime import runtime_binding
from runtime.materials.material_processing import (
    claim_next_material_processing_run,
    execute_claimed_material_processing_run,
)
from runtime.sources.source_normalization import (
    create_draft,
    normalize_next,
    read_sources,
    upload_source,
)
from runtime.sources.source_revisions import create_revision
from runtime.storage.knowledge_structures import read_knowledge_structure


def pdf(text):
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), text)
        return document.tobytes()


def keep_response(request):
    return {
        "assignments": {
            str(concept["h"]): {
                "concept_source": concept["evidence"][0],
                "decision": {
                    "action": "keep",
                    "target": None,
                    "issue": "none",
                    "reason": "保留來源中的獨立觀念。",
                    "evidence": concept["evidence"][1:],
                },
            }
            for concept in request["concepts"]
        },
        "alias_edits": [],
        "claim_edits": [],
        "relation_edits": [],
    }


@pytest.fixture
def revisions(closed_loop, monkeypatch):
    learner, _, settings, _, dsn, _ = closed_loop
    settings["runtime_lock"]["material_semantics"]["max_concurrency"] = 1
    from pdf_evidence import material_pipeline
    import runtime.materials.material_processing as processing

    monkeypatch.setattr(
        processing, "runtime_preflight", lambda config: runtime_binding(config)
    )
    monkeypatch.setattr(
        material_pipeline, "material_request_fits", lambda *_, **kwargs: True
    )
    actual = material_pipeline.analyze_material
    from backend.tests.consolidation_test_support import keep_consolidation_response

    monkeypatch.setattr(
        "runtime.review.material_review.request_semantics",
        lambda _client, **kw: keep_response(kw["request"]),
    )
    monkeypatch.setattr(
        "runtime.review.material_consolidation.request_semantics",
        lambda _client, **kw: keep_consolidation_response(kw["request"]),
    )
    requests = []

    def semantic(_client, **kwargs):
        request = kwargs["request"]
        requests.append(deepcopy(request))
        rows = [
            row
            for section in request["sections"]
            for row in section["evidence"]
            if row[2] != "heading"
        ]
        result = {
            "concepts": [
                {
                    "l": "教材概念",
                    "a": [],
                    "c": [
                        {"m": f"教材說明了 {row[3].split()[1]} 的用法。", "s": [row[0]]}
                    ],
                }
                for row in rows
            ],
            "relations": [],
        }
        return result

    def analyze(*args, **kwargs):
        return actual(*args, **kwargs, semantic_call=semantic)

    monkeypatch.setattr(processing, "analyze_material", analyze)
    material = create_draft(
        learner.learner_id, "Combined textbook", "new-material", dsn=dsn
    )

    def add(name, text):
        identity = upload_source(
            learner.learner_id,
            material,
            pdf(text),
            name,
            "application/pdf",
            str(uuid4()),
            dsn=dsn,
        )
        assert normalize_next(dsn=dsn)
        return next(
            source["normalization_id"]
            for source in read_sources(learner.learner_id, material, dsn=dsn)["sources"]
            if source["source_id"] == identity
        )

    def start(ids, key, base=None):
        return create_revision(
            learner.learner_id,
            material,
            ids,
            key,
            settings,
            base_revision=base,
            dsn=dsn,
        )

    def execute():
        claim = claim_next_material_processing_run(dsn=dsn)
        return execute_claimed_material_processing_run(claim, settings, dsn=dsn)

    first = add("A.pdf", "A stack uses LIFO to remove the last inserted element first.")
    start([first], "initial")
    initial_run = execute()
    assert initial_run.status == "succeeded", initial_run.error_code
    document = read_knowledge_structure(
        learner.learner_id,
        material,
        run_id=initial_run.run_id,
        dsn=dsn,
    ).document
    return (
        learner,
        material,
        settings,
        dsn,
        add,
        start,
        execute,
        initial_run,
        document,
        requests,
    )
