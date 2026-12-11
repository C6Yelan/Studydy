"""驗證 runtime.review.material_review 接受的翻譯提示。

測試情境：
- 要求保留原文的技術字面。
- 允許在翻譯不妥時保留原文。
環境：不需資料庫。
"""

from copy import deepcopy

import pytest

from knowledge_map.localization import POLICY
from runtime.review.material_review import _checked_review
from backend.tests.review_test_support import (
    Archive,
    view,
    prepare,
    proposal,
    wire_proposal,
)


@pytest.mark.parametrize(
    "edit, expected, call_count",
    [
        pytest.param("corrected", "效率 敘述 使用8個資源單位。", 1, id="corrected"),
        pytest.param("omitted", None, 1, id="omitted"),
        pytest.param("invalid_literal", None, 2, id="invalid_literal"),
    ],
)
def test_review_translation_hints_keep_literals_and_allow_retaining_original(
    tmp_path, monkeypatch, edit, expected, call_count
):
    document = view()
    document["concepts"][4]["claims"][0]["text"] = "效率 формулировка 使用8個資源單位。"
    unit = prepare(document)
    archive = Archive(tmp_path / "archive")
    requests = []

    def model(*_, **kwargs):
        requests.append(deepcopy(kwargs["request"]))
        value = proposal()
        if edit != "omitted":
            template = kwargs["request"]["language_corrections"][0]["text"]
            meaning = (
                template.replace("формулировка", "敘述")
                if edit == "corrected"
                else "效率 敘述 使用9個資源單位。"
            )
            value["claim_edits"] = [
                {
                    "claim": 4,
                    "meaning": meaning,
                    "reason": "修正混入的外語詞。",
                    "evidence": [4],
                }
            ]
        return wire_proposal(value)

    monkeypatch.setattr("runtime.review.material_review.request_semantics", model)
    lock = {
        "material_semantics": {"localization_policy": POLICY},
        "material_review": {"prompt": "synthetic"},
    }
    result, calls = _checked_review(unit, 1, lock, archive, None, archive.check)
    assert calls == len(requests) == call_count
    assert [(edit["claim"], edit["meaning"]) for edit in result["claim_edits"]] == (
        [(4, expected)] if expected is not None else []
    )
    assert unit.claims[4]["text"] == "效率 формулировка 使用8個資源單位。"
    assert all(
        r["language_corrections"][0]["claim"] == 4
        and r["language_corrections"][0]["original_evidence"] == [4]
        for r in requests
    )
