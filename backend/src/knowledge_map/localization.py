"""補譯仍含外文的學習文字，保留技術字面值與原始引用。

- 找出需要補譯的概念名稱、Claim 和關係理由。
- 分批翻譯及補正。兩輪後仍未通過的 Claim 或關係會移除，概念則保留原名。
關係：pdf_evidence/semantic_blocks.py 呼叫 localize_block。代號與字面值檢查來自 claim_literals。
流程位置：子圖回應 → 局部補譯 → 重新投影並交給後續教材審查。
"""

from copy import deepcopy
import re

from .structure_rules import (
    MAX_CLAIM_TEXT_LENGTH,
    MAX_CONCEPT_NAME_LENGTH,
    MAX_RELATION_REASON_LENGTH,
)
from .claim_literals import LITERAL_TOKEN_PATTERN, mask_literals, restore_literals, EXCERPT_PROJECTION, LITERAL_REPAIR, quoted_sources
from .semantic_projection import _expand_claim, _project_claim, spoken_handles_and_evidence_ids

POLICY = "traditional-chinese-literals/v2"


def _chinese(text):
    # 以 U+3400–U+9FFF 判斷是否含漢字，這個檢查本身不區分繁體與簡體。
    return isinstance(text, str) and re.search(r"[\u3400-\u9fff]", text) is not None


def _needs_translation(text, sources=()):
    if not _chinese(text):
        return True
    prose, _ = mask_literals(text)
    # 先遮住保留字面值。剩餘文字若含 U+0400–U+1CFF、假名或韓文字元，或連續至少四個希臘字母，便要求補譯。
    if re.search(
        r"[\u0400-\u1cff\u3040-\u30ff\uac00-\ud7af]|[\u0370-\u03ff]{4,}", prose
    ):
        return True
    # PDF 的獨立圖解標籤可能被串成「un believ able」。只接受原引用中
    # 各自獨立的單字標題；一般英文敘述、未引用的標籤仍須翻譯。
    labels = {
        value.casefold()
        for source in sources
        if source.get("kind") == "heading"
        for value in [source.get("exact_text", source.get("quote", "")).strip()]
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", value)
    }
    # 遮罩後連續三個以上小寫英文字視為未譯敘述，除非全是這筆 Claim 所引用的單字圖解標籤。
    return any(
        not all(word in labels for word in match[0].split())
        for match in re.finditer(r"\b[a-z]+(?:[ -]+[a-z]+){2,}\b", prose)
    )


def localize_block(response, context, bundle, call, dropped):
    """兩輪翻譯仍不合格的重點和關係會移除並計入 dropped，概念名稱則保留原文。"""
    result = deepcopy(response)
    items, targets = {}, {}
    evidence = {e["evidence_id"]: e for e in bundle["evidence"]}
    excerpt_handles, excerpt_evidence_ids = spoken_handles_and_evidence_ids(context)

    def project(claim):
        expanded = _expand_claim(claim, context["evidence"], excerpt_handles=excerpt_handles)
        return _project_claim(
            expanded, evidence,
            excerpts=expanded is not None and any(isinstance(ref, dict) for ref in claim["s"]),
            excerpt_evidence_ids=excerpt_evidence_ids,
        )

    def sources_for(projected):
        return quoted_sources(
            projected["source_spans"], evidence,
            excerpts=projected["projection"] == EXCERPT_PROJECTION,
            excerpt_evidence_ids=excerpt_evidence_ids,
        )

    def add(key, text, target, field, *, maximum=MAX_CLAIM_TEXT_LENGTH, sources=None):
        if sources:
            parts, literals = [], {}
            for source in sources:
                part, protected = mask_literals(
                    source["exact_text"], source["kind"], token_start=len(literals)
                )
                # 連續純字面值（例如表格數值）不需逐格翻譯；保留原順序與分隔，
                # 合成一個必須完整還原的片段，避免模型抄回長串代號時漏格。
                if part in protected and parts and parts[-1] in literals:
                    literals[parts[-1]] += "\n\n" + protected[part]
                    continue
                parts.append(part)
                literals.update(protected)
            masked = "\n\n".join(parts)
        else:
            masked, literals = mask_literals(text)
        items[key] = {
            "text": masked,
            "literals": literals,
            "kind": "概念名稱"
            if field == "l"
            else "關係理由"
            if field == "r"
            else "學習重點",
        }
        targets[key] = (target, field, maximum)

    for index, concept in enumerate(result["concepts"]):
        if _needs_translation(concept["l"]):
            add(f"label_{index}", concept["l"], concept, "l", maximum=MAX_CONCEPT_NAME_LENGTH)
        for number, claim in enumerate(concept["c"]):
            projected = project(claim)
            if projected is None:
                continue
            sources = sources_for(projected)
            if projected["projection"] == LITERAL_REPAIR or _needs_translation(
                projected["text"], sources
            ):
                original = " ".join(source["exact_text"] for source in sources)
                literal_source = " ".join(projected["text"].split()) == " ".join(
                    original.split()
                )
                add(
                    f"claim_{index}_{number}",
                    projected["text"],
                    claim,
                    "m",
                    # 文字與引用原文相同時，逐來源分開遮罩，以保留各區塊的字面值。
                    sources=sources if literal_source else None,
                )
    for index, relation in enumerate(result["relations"]):
        if _needs_translation(relation["r"]):
            add(f"relation_{index}", relation["r"], relation, "r", maximum=MAX_RELATION_REASON_LENGTH)
    keys = list(items)
    # 每批最多四項，第一次翻譯後只重送未通過的項目，再補正一次。
    for start in range(0, len(keys), 4):
        batch = keys[start : start + 4]
        pending = {key: items[key] for key in batch}
        # 已通過的項目直接保留；只讓失敗項目依具體原因修正一次。
        for attempt in range(2):
            properties = {
                key: {"type": "string", "minLength": 1, "maxLength": targets[key][2]}
                for key in pending
            }
            schema = {
                "type": "object",
                "additionalProperties": False,
                "required": list(pending),
                "properties": properties,
            }
            translated = call({"localization": pending}, schema)
            if not isinstance(translated, dict) or set(translated) != set(pending):
                raise ValueError("SEMANTIC_OUTPUT_INVALID")
            failed = {}
            for key in pending:
                target, field, maximum = targets[key]
                reason = None
                try:
                    value = restore_literals(translated[key], items[key]["literals"])
                except ValueError:
                    reason = (
                        "每個保留代號必須原樣出現恰好一次，不可遺漏、重複或新增代號。"
                    )
                    if isinstance(translated[key], str):
                        missing = [
                            token
                            for token in items[key]["literals"]
                            if token not in translated[key]
                        ]
                        repeated = [
                            token
                            for token in items[key]["literals"]
                            if translated[key].count(token) > 1
                        ]
                        unknown = [
                            token
                            for token in LITERAL_TOKEN_PATTERN.findall(translated[key])
                            if token not in items[key]["literals"]
                        ]
                        reason += f" 本次遺漏：{missing}；重複：{repeated}；未知：{unknown}。請逐項對照原文補回，不直接刪除相關條件。"
                if reason is None:
                    if not _chinese(value):
                        reason = "須有繁體中文說明；若內容全為表格值、模型名稱或公式，加入簡短中文引介並保留所有代號。"
                    elif len(" ".join(value.split())) > maximum:
                        reason = (
                            f"還原字面值後不得超過 {maximum} 字元，請縮短中文敘述。"
                        )
                    elif field == "m":
                        projected = project({**target, "m": value})
                        if projected is not None:
                            sources = sources_for(projected)
                            if projected["projection"] == LITERAL_REPAIR:
                                reason = "還原後仍改變來源技術值；只能翻譯散文，保留來源所有數字、單位、程式與公式，不新增技術值。"
                            elif _needs_translation(projected["text"], sources):
                                reason = "仍含未翻譯的外文敘述，須譯成繁體中文；只有保留代號內的原文不可改寫。"
                    elif _needs_translation(value):
                        reason = "仍含未翻譯的外文敘述，全部一般敘述須忠實譯成繁體中文；英文技術術語可保留原文。"
                if reason:
                    failed[key] = {
                        **items[key],
                        "previous_output": translated[key],
                        "correction": reason,
                    }
                    continue
                # 名稱翻譯成功時保留原名為別名，讓原稱呼仍能對到這個概念。
                if field == "l" and target["l"] not in target["a"]:
                    target["a"].append(target["l"])
                target[field] = value
            if not failed:
                break
            if attempt == 1:
                for key in failed:
                    target, field, _ = targets[key]
                    if field == "m":
                        target["dropped"] = True
                        dropped["claims"] = dropped.get("claims", 0) + 1
                    elif field == "r":
                        target["dropped"] = True
                        dropped["relations"] = dropped.get("relations", 0) + 1
                    # 概念名稱翻不好時保留原文名稱；名稱不是 Evidence，不影響重點與來源。
            pending = failed
    for concept in result["concepts"]:
        concept["c"] = [claim for claim in concept["c"] if not claim.get("dropped")]
    result["relations"] = [r for r in result["relations"] if not r.get("dropped")]
    return result
