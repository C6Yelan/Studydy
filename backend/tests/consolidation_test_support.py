"""為教材去重整併測試建立 knowledge_map.structure 輸入。

主要內容：
- 從合成段落建立概念與關係。
- 用記憶體保存階段結果，提供保留原文與核准檢查的受控回應。
環境：不需資料庫。
"""

from copy import deepcopy

from knowledge_map.structure import (
    SemanticState,
    apply_semantic_response,
    build_document_context,
)
from backend.tests.structure_fixtures import _block, _page, build_knowledge_structure


def document(texts=None, labels=None, relations=None):
    texts = texts or [
        "任務重試最多 8 次，仍未完成就停止。",
        "任務重試最多 8 次，仍未完成就停止。",
        "實驗乙在 k=5 時比較停止策略，僅適用測試環境。",
    ]
    labels = labels or ["有限重試", "重試上限", "有限重試"]
    context = build_document_context(
        [_page(i + 1, [_block(i + 1, 0, "paragraph", t)]) for i, t in enumerate(texts)],
        page_count=len(texts),
    )
    state = SemanticState()
    apply_semantic_response(
        {
            "concepts": [
                {"k": str(i), "l": label, "a": [], "c": [{"m": None, "s": [i]}]}
                for i, label in enumerate(labels)
            ],
            "relations": relations or [],
        },
        context=context,
        bundle={"evidence": context["evidence"], "sections": context["sections"]},
        state=state,
    )
    return build_knowledge_structure(
        context,
        state,
        source_sha256="1" * 64,
        run_id="00000000-0000-4000-8000-000000000001",
        produced_at="2026-09-21T00:00:00+00:00",
        runtime_lock_sha256="2" * 64,
        model_id="google/gemma-4-31B-it-qat-w4a16-ct",
        model_revision="52f3f65bc7a02d555763bc923bd1d9094898219d",
        semantic_calls=1,
        ocr_calls=0,
    )


def keep(payload):
    return {
        "concepts": [
            {
                "concepts": [c["h"]],
                "title_from": c["h"],
                "claims": [{"claims": [h], "text": None} for h in c["claims"]],
                "reason": "獨立觀念。",
            }
            for c in payload["concepts"]
        ]
    }


def keep_consolidation_response(request):
    if request["operation"] == "consolidation_candidates":
        return {"groups": []}
    if request["operation"] == "consolidation_rewrite":
        return keep(request)
    return approved(request)


class ConsolidationArchive:
    def __init__(self):
        self.values = {}

    def save_review(self, key, value):
        self.values[key] = deepcopy(value)

    def load_review(self, key, **kwargs):
        return self.values.get("cache-" + key)


def approved(request):
    return {
        "checks": [
            {
                "concept": h,
                "equivalent_concepts": True,
                "preserves_unique_information": True,
                "sources_support_text": True,
                "duplicates_removed": True,
                "reason": "逐項保留來源與獨有條件。",
            }
            for h in request["check_concepts"]
        ]
    }
