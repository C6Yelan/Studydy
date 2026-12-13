"""讓模型逐批處理來源，並由程式維護跨批次的概念身分與引用。

- 建立單批請求與回應格式。
- 投影模型回應，必要時請模型重選逐字稿節錄。
- 將完成的子圖合併到共用分析狀態。
關係：pdf_evidence/semantic_blocks.py 呼叫本檔，單批投影沿用 semantic_projection。
流程位置：Evidence 批次 → 各批模型回應 → 合併語意狀態。
"""

from copy import deepcopy
from .structure_rules import (
    MAX_CLAIM_TEXT_LENGTH,
    MAX_CONCEPT_NAME_LENGTH,
    MAX_RELATION_REASON_LENGTH,
)
from .claim_literals import quote_error
from .semantic_projection import (
    SemanticState,
    semantic_request,
    semantic_response_schema,
    apply_semantic_response,
    _expand_claim,
    _project_claim,
    spoken_handles_and_evidence_ids,
)
from content_identity import canonical_sha256

POLICY = "independent-evidence-blocks/v1"


def request_view(request):
    return {
        key: request[key]
        for key in ("sections", "source_pages", "source_policy", "learning_scopes", "spoken_sources")
        if key in request
    }


def block_request(context, bundle):
    return request_view(semantic_request(context, bundle))


def block_schema(handles, *, excerpt_handles=frozenset()):
    excerpt_handles = set(handles) & set(excerpt_handles)
    schema = semantic_response_schema(handles)
    concept = schema["properties"]["concepts"]["items"]
    # 子圖的概念不要求 k，由程式按位置產生。c 至少含一筆 Claim，m 必須是文字，不能用 null 代替敘述。
    concept["required"].remove("k")
    concept["properties"].pop("k")
    concept["properties"]["l"]["maxLength"] = MAX_CONCEPT_NAME_LENGTH
    concept["properties"]["a"]["items"]["maxLength"] = MAX_CONCEPT_NAME_LENGTH
    concept["properties"]["c"]["minItems"] = 1
    concept["properties"]["c"]["items"]["properties"]["m"]["type"] = "string"
    concept["properties"]["c"]["items"]["properties"]["m"]["maxLength"] = MAX_CLAIM_TEXT_LENGTH
    if excerpt_handles:
        excerpt = {
            "type": "object", "additionalProperties": False,
            "required": ["e", "q"],
            "properties": {
                "e": {"type": "integer", "enum": [h for h in handles if h in excerpt_handles]},
                "q": {"type": "string", "minLength": 1},
            },
        }
        whole = [h for h in handles if h not in excerpt_handles]
        concept["properties"]["c"]["items"]["properties"]["s"]["items"] = (
            {"anyOf": [{"type": "integer", "enum": whole}, excerpt]} if whole else excerpt
        )
    relation = schema["properties"]["relations"]["items"]
    for key in ("s", "t"):
        relation["properties"][key] = {"type": "integer", "minimum": 0}
    relation["properties"]["e"]["items"] = {"type": "integer", "enum": handles}
    relation["properties"]["r"]["maxLength"] = MAX_RELATION_REASON_LENGTH
    return schema


def project_block(context, bundle, identity, response):
    if (
        not isinstance(response, dict)
        or set(response) != {"concepts", "relations"}
        or not isinstance(response["concepts"], list)
        or not isinstance(response["relations"], list)
    ):
        raise ValueError("SEMANTIC_OUTPUT_INVALID")

    # 批次身分加本地索引產生 64 位十六進位 SHA-256，正好符合全域 key 的長度上限。
    def key(index):
        return canonical_sha256({"block": identity, "index": index})

    concepts, relations = [], []
    for index, concept in enumerate(response["concepts"]):
        if not isinstance(concept, dict) or set(concept) != {"l", "a", "c"}:
            raise ValueError("SEMANTIC_OUTPUT_INVALID")
        concepts.append({"k": key(index), **concept})
    for relation in response["relations"]:
        if (
            not isinstance(relation, dict)
            or set(relation) != {"s", "t", "k", "r", "e", "c"}
            or type(relation["s"]) is not int
            or type(relation["t"]) is not int
        ):
            raise ValueError("SEMANTIC_OUTPUT_INVALID")
        # 越界索引不會變成有效概念，仍由既有關係檢核拒絕。
        relations.append({**relation, "s": key(relation["s"]), "t": key(relation["t"])})
    result = SemanticState()
    apply_semantic_response(
        {"concepts": concepts, "relations": relations},
        context=context,
        bundle=bundle,
        state=result,
    )
    return result


def repair_excerpt_quotes(response, context, bundle, call):
    """只請模型重選未通過逐字／邊界驗證的口語引用一次，不猜字、不改寫已生成的主張。"""
    handles, excerpt_evidence_ids = spoken_handles_and_evidence_ids(context)
    evidence = {e["evidence_id"]: e for e in bundle["evidence"]}
    pending, targets = {}, {}
    for ci, concept in enumerate(response["concepts"]):
        for qi, claim in enumerate(concept["c"]):
            if not isinstance(claim, dict) or set(claim) != {"m", "s"} or not isinstance(claim["s"], list):
                continue
            # 只重選含口語索引或節錄物件的引用，一般全文引用不進這條補正路徑。
            if not any(isinstance(ref, dict) or (type(ref) is int and ref in handles) for ref in claim["s"]):
                continue
            expanded = _expand_claim(claim, context["evidence"], excerpt_handles=handles)
            if _project_claim(expanded, evidence, excerpts=True, excerpt_evidence_ids=excerpt_evidence_ids) is not None:
                continue
            key = f"claim_{ci}_{qi}"
            failures = []
            if expanded is not None:
                for index, span in enumerate(expanded["source_spans"]):
                    reason = quote_error(evidence.get(span["evidence_id"]), span["quote"],
                                         spoken=span["evidence_id"] in excerpt_evidence_ids)
                    if reason is not None:
                        failures.append({"source_index": index, "reason": reason})
            pending[key] = {"meaning": claim["m"], "previous_sources": claim["s"],
                            "source_errors": failures}
            targets[key] = (ci, qi)
    if not pending:
        return response
    request = block_request(context, bundle)
    rows = [row for section in request["sections"] for row in section["evidence"]]
    source_schema = deepcopy(block_schema(
        [row[0] for row in rows], excerpt_handles=handles
    )["properties"]["concepts"]["items"]["properties"]["c"]["items"]["properties"]["s"])
    # 找不到支持時回空陣列，仍由投影拒收並留下 needs_review，不能造引用湊成功。
    source_schema["minItems"] = 0
    corrected = call(
        {"quote_corrections": pending, "evidence": rows,
         "source_pages": request.get("source_pages", []),
         "spoken_sources": request.get("spoken_sources", {})},
        {"type": "object", "additionalProperties": False, "required": list(pending),
         "properties": {key: source_schema for key in pending}},
    )
    if not isinstance(corrected, dict) or set(corrected) != set(pending):
        raise ValueError("SEMANTIC_OUTPUT_INVALID")
    result = deepcopy(response)
    for key, (ci, qi) in targets.items():
        result["concepts"][ci]["c"][qi]["s"] = corrected[key]
    return result


def merge_block(state, block):
    # 同一批的本地索引會產生相同的全域 key。重複合併這批結果時視為 checkpoint 錯誤。
    if any(key in state.concepts for key in block.concepts):
        raise ValueError("ANALYSIS_CHECKPOINT_INVALID")
    state.concepts.update(block.concepts)
    state.relations.extend(block.relations)
    for field in ("rejected_claims", "rejected_relations", "literal_repairs"):
        setattr(state, field, getattr(state, field) + getattr(block, field))
    # 不覆寫原有概念或清除人工複核提示；跨塊同義名稱允許分開保留。
    state.source_review_required |= block.source_review_required
