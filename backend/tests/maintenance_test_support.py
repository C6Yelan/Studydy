"""為 runtime.materials.maintenance_reanalysis 建立可重分析的合成教材。

主要內容：
- 提供已發布的合成教材，可選擇先再發布一版，作為重分析的基準。
- 用受控模型回應走重分析及教材合併，供案例核對發布結果。
環境：需隔離 PostgreSQL。
"""

from copy import deepcopy

import pytest

from backend.tests.note_test_support import answer
from backend.tests.source_revision_test_support import keep_response
from backend.tests.model_fixtures import model_transport
from runtime.materials import maintenance_reanalysis as maintenance
from runtime.storage.knowledge_structures import read_knowledge_structure
from backend.tests.consolidation_test_support import keep_consolidation_response


@pytest.fixture
def maintained(revisions, monkeypatch, request):
    from pdf_evidence.material_pipeline import analyze_material

    owner, material, settings, dsn, add, start, execute, first, original, requests = (
        revisions
    )
    if getattr(request, "param", 1) == 2:
        second = add("B.pdf", "A queue removes the earliest inserted element first.")
        start([second], "two-concept-fixture", original["revision"])
        prior = execute()
        assert prior.status == "succeeded"
        original = read_knowledge_structure(
            owner.learner_id, material, run_id=prior.run_id, dsn=dsn
        ).document
    monkeypatch.setattr(maintenance, "MATERIAL_ID", material)
    monkeypatch.setattr(
        "runtime.materials.material_processing.analyze_material", analyze_material
    )
    sent = []

    def provider(path, body):
        assert path == "/v1/chat/completions"
        request = body["request"]
        sent.append(deepcopy(request))
        if "chapter_count" in request:
            return {
                "chapters": [
                    {"title": "堆疊操作方式", "start": 0},
                    {"title": "佇列操作方式", "start": 1},
                ]
            }
        if (
            request.get("phase") in ("select_summary", "review_paragraph")
            or request.get("kind") == "summary"
        ):
            return answer(request)
        if "operation" in request:
            return keep_consolidation_response(request)
        if "sections" not in request:
            return keep_response(request)
        rows = [
            row
            for section in request["sections"]
            for row in section["evidence"]
            if row[2] != "heading"
        ]
        assert rows  # 同來源仍須送完整原文，不可落入增量零頁或review-only。
        return {
            "concepts": [
                {
                    "l": f"教材概念 {row[3].split()[1]}",
                    "a": [],
                    "c": [
                        {"m": f"教材說明了 {row[3].split()[1]} 的用法。", "s": [row[0]]}
                    ],
                }
                for row in rows
            ],
            "relations": [],
        }

    model_transport(monkeypatch, provider)
    return owner, material, settings, dsn, execute, original, sent
