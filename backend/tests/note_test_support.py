"""為 runtime.notes.material_notes 的排隊與生成測試建立教材入口。

主要內容：
- 共享可引用的題組教材與筆記 API client。
- 提供帶原文證據的受控回答，讓工作佇列可在測試中執行。
環境：需隔離 PostgreSQL。
"""

from fastapi.testclient import TestClient

from backend.tests.assessment_fixtures import concept_fixture
from backend.tests.product_fixtures import ORIGIN, _app
from runtime.notes import material_notes as mn


def answer(request):
    if request.get("phase") == "select_summary":
        chosen = {
            q["ref"] for q in [q for c in request["concepts"] for q in c["claims"]][:5]
        }
        return {
            "concepts": [
                {
                    "concept": c["ref"],
                    "claim_ids": [q["ref"] for q in c["claims"] if q["ref"] in chosen],
                }
                for c in request["concepts"]
            ]
        }
    if request.get("phase") == "review_paragraph":
        return {
            "checks": [
                {"part": part, "missing_evidence": [], "supported": True, "reason": ""}
                for part in request["parts"]
            ],
            "coverage": [
                {
                    "claim": ref,
                    "explained": True,
                    "note_parts": ["blocks.0"],
                    "reason": "",
                }
                for ref in request["coverage_claims"]
            ],
        }
    return {
        "paragraphs": [
            {
                "heading": c["label"],
                "level": 1,
                "blocks": [{"type": "text", "text": q["text"]}],
                "claim_ids": [q["claim_id"]],
                "evidence_ids": q.get("evidence_ids")
                or [e["evidence_id"] for e in q["evidence"]],
            }
            for c in request["concepts"]
            for q in c["claims"]
        ]
    }


def setup(closed_loop, tmp_path, monkeypatch, *, source_review_required=False):
    f = concept_fixture(closed_loop, 2, source_review_required=source_review_required)
    client = TestClient(_app(f["dsn"], tmp_path, monkeypatch), base_url=ORIGIN)
    client.cookies.set("studydy_session", f["token"])
    return (
        f,
        client,
        f"/v1/materials/{f['source'].material_id}/knowledge-structures/{f['document']['revision']}/notes",
    )


def drain(f, call=answer):
    while mn.step(dsn=f["dsn"], call=call):
        pass
