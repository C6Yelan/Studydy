"""教材審查共用合成資料與暫存 archive。

由 knowledge_map.material_review 和 runtime.review 的審查與補正測試共用合成提案、證據與記憶體 archive。
環境：不需資料庫。
"""

from copy import deepcopy
from threading import Event, Lock
import json

from knowledge_map.material_review import _pack_review


def wire_proposal(value):
    """模型以固定概念欄位回覆；儲存及整理仍使用已驗證的 canonical proposal。"""
    result = deepcopy(value)
    if isinstance(result, dict) and isinstance(result.get("assignments"), list):
        rows = result["assignments"]
        assert len({row["concept"] for row in rows}) == len(rows)
        result["assignments"] = {
            str(row["concept"]): {
                "concept_source": row["evidence"][0],
                "decision": {
                    **{key: value for key, value in row.items() if key != "concept"},
                    "evidence": row["evidence"][1:],
                },
            }
            for row in rows
        }
        for edit in result.get("alias_edits", []):
            refs = edit["evidence"]
            edit["concept_source"], edit["evidence"] = refs[0], refs[1:]
    return result


def view():
    labels = ["角色分類", "角色甲", "角色乙", "授課教師", "效率"]
    texts = [
        "角色分類包括角色甲與角色乙。",
        "角色甲負責提供資訊。",
        "角色乙負責對外聯絡。",
        "授課教師：某老師。",
        "效率 Efficiency 使用8個單位的資源。",
    ]
    concepts = []
    for index, (label, text) in enumerate(zip(labels, texts)):
        evidence = {
            "evidence_id": f"e{index}",
            "source_id": "source",
            "source_name": "synthetic.pdf",
            "normalized_page": 1,
            "page": 1,
            "block_order": index,
            "kind": "paragraph",
            "quote": text,
        }
        concepts.append(
            {
                "concept_id": f"c{index}",
                "label": label,
                "aliases": ["Efficiency", "Effectiveness"] if index == 4 else [],
                "section_ids": ["s0"],
                "claims": [
                    {"claim_id": f"q{index}", "text": text, "evidence": [evidence]}
                ],
            }
        )
    return {
        "schema": "knowledge-structure-view/v1",
        "knowledge_structure_revision": "original",
        "concepts": concepts,
        "document_tree": {"sections": [{"section_id": "s0", "title": "角色分類"}]},
        "relations": [
            {
                "relation_id": "r0",
                "source_concept_id": "c1",
                "target_concept_id": "c0",
                "type": "part_of",
                "learner_reason": "甲是分類之一。",
                "evidence_refs": ["e0", "e1"],
            },
            {
                "relation_id": "r1",
                "source_concept_id": "c2",
                "target_concept_id": "c0",
                "type": "part_of",
                "learner_reason": "乙是分類之一。",
                "evidence_refs": ["e0", "e2"],
            },
        ],
        "initial_learning_path": [
            {
                "position": index + 1,
                "concept_id": f"c{index}",
                "reason": "document_order",
            }
            for index in range(5)
        ],
    }


def prepare(document=None, first_page=1, last_page=1, title="角色"):
    source_view = view() if document is None else document

    def in_scope(item):
        return (
            item["source_id"] == "source"
            and first_page <= item["normalized_page"] <= last_page
        )

    concepts = [
        concept
        for concept in source_view["concepts"]
        if any(
            in_scope(item) for claim in concept["claims"] for item in claim["evidence"]
        )
    ]
    all_evidence = {
        item["evidence_id"]: item
        for concept in source_view["concepts"]
        for claim in concept["claims"]
        for item in claim["evidence"]
    }
    owned = {
        item["evidence_id"]
        for concept in concepts
        for claim in concept["claims"]
        for item in claim["evidence"]
    }
    evidence = sorted(
        (item for key, item in all_evidence.items() if key in owned or in_scope(item)),
        key=lambda item: (
            item["source_id"],
            item["normalized_page"],
            item["block_order"],
            item["evidence_id"],
        ),
    )
    return _pack_review(source_view, concepts, evidence, title)


def proposal():
    return {
        "assignments": [
            {
                "concept": index,
                "action": "keep",
                "target": None,
                "issue": "none",
                "reason": "來源有定義。",
                "evidence": [index],
            }
            for index in range(5)
        ],
        "alias_edits": [],
        "claim_edits": [],
        "relation_edits": [],
    }


def inputs(groups=16):
    template = view()
    full = deepcopy(template)
    full["concepts"], full["relations"], full["initial_learning_path"] = [], [], []
    for group in range(groups):
        prefix = f"g{group}-"
        for c in deepcopy(template["concepts"]):
            c["concept_id"] = prefix + c["concept_id"]
            for q in c["claims"]:
                q["claim_id"] = prefix + q["claim_id"]
                for e in q["evidence"]:
                    e["evidence_id"] = prefix + e["evidence_id"]
                    e["page"] = e["normalized_page"] = group + 1
            full["concepts"].append(c)
        for r in deepcopy(template["relations"]):
            for key in ("relation_id", "source_concept_id", "target_concept_id"):
                r[key] = prefix + r[key]
            r["evidence_refs"] = [prefix + e for e in r["evidence_refs"]]
            full["relations"].append(r)
    full["initial_learning_path"] = [
        {"position": i + 1, "concept_id": c["concept_id"], "reason": "document_order"}
        for i, c in enumerate(full["concepts"])
    ]
    units = []
    for group in range(groups):
        concepts = full["concepts"][group * 5 : (group + 1) * 5]
        evidence = [e for c in concepts for q in c["claims"] for e in q["evidence"]]
        units.append(_pack_review(full, concepts, evidence, f"synthetic-{group}"))
    return full, units


class Archive:
    """獨立暫存目錄；持久化回應並在寫入前檢查本次取消，不冒充產品 DB 測試。"""

    def __init__(self, root):
        self.root = root
        root.mkdir()
        self.cancelled = Event()
        self.mutex = Lock()
        self.requests = []

    def check(self):
        if self.cancelled.is_set():
            raise RuntimeError("test_cancelled")

    def load_review(self, key, *, validate_response):
        path = self.root / f"cache-{key}.json"
        if path.exists():
            response = json.loads(path.read_text())
            validate_response(response)
            return response
        return None

    def prepare_review_call(self, index, key, request, *, attempt=0):
        self.check()
        with self.mutex:
            self.requests.append((index, attempt))

    def save_review(self, name, data):
        with self.mutex:
            self.check()
            path = self.root / (name + ".json")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data))
